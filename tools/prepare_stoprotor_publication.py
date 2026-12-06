"""Create a fresh publication package from immutable local results; never launch SST."""
from pathlib import Path
import gzip
import hashlib
import json
import shutil
import subprocess
import tarfile

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from rotortools.results_archive import digest, process

REPO=Path(__file__).resolve().parents[1]
LOCAL=REPO/'local-runs'
OUT=REPO/'results/stoprotor/evaluation-20261206'
OLD=LOCAL/'stoprotor-evaluation-20261205-v1'
CORRECTED=LOCAL/'tier1-max-accounting-20261206-v1'
T2=LOCAL/'stoprotor-tier2-20261206-v1'
T3=LOCAL/'stoprotor-tier3-20261206-v1'
SUP=LOCAL/'stoprotor-supplemental-20261206-v1'
CONTROL=LOCAL/'tier3-supplemental-preparation-20261206-v1'
COUNTERS={'rlb_expired':'Int64','rlb_rerelayed':'Int64'}

def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))

def records(root,wl):
    return pd.read_csv(root/f'stoprotor/{wl}/completion/runs.csv',dtype=COUNTERS).to_dict('records')

class SplitWriter:
    def __init__(self,directory):
        self.directory=directory;self.stream=None;self.parts=[];self.whole=hashlib.sha256()
        self.limit=48*1024*1024;self.total=0
    def write(self,data):
        view=memoryview(data);length=len(view)
        while view:
            if self.stream is None:
                self.path=self.directory/f'local-runs.tar.gz.part{len(self.parts):03d}'
                self.stream=self.path.open('xb');self.size=0;self.partsha=hashlib.sha256()
            block=view[:self.limit-self.size];self.stream.write(block)
            self.partsha.update(block);self.whole.update(block);self.size+=len(block);self.total+=len(block)
            view=view[len(block):]
            if self.size==self.limit:self.finish_part()
        return length
    def finish_part(self):
        if self.stream:
            self.stream.close();self.stream=None
            self.parts.append(dict(name=self.path.name,bytes=self.size,sha256=self.partsha.hexdigest()))
    def flush(self):
        if self.stream:self.stream.flush()

def make_archive():
    files=sorted(p for p in LOCAL.rglob('*') if p.is_file())
    inventory={p.relative_to(REPO).as_posix():dict(bytes=p.stat().st_size,sha256=digest(p)) for p in files}
    directory=OUT/'archive';directory.mkdir()
    writer=SplitWriter(directory)
    with gzip.GzipFile(filename='',mode='wb',fileobj=writer,mtime=0,compresslevel=6) as compressed:
        with tarfile.open(fileobj=compressed,mode='w|') as archive:
            for p in files:
                name=p.relative_to(REPO).as_posix();item=tarfile.TarInfo(name)
                item.size=inventory[name]['bytes'];item.mode=0o644;item.mtime=0
                with p.open('rb') as stream:archive.addfile(item,stream)
    writer.finish_part()
    manifest=dict(schema=1,description='Complete byte-preserved local-runs snapshot, including raw outputs, superseded results, diagnostics and validation evidence.',
        archive_sha256=writer.whole.hexdigest(),parts=writer.parts,files=inventory,
        raw_bytes=sum(f['bytes'] for f in inventory.values()),compressed_bytes=writer.total)
    (directory/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    proof=process(directory/'manifest.json')
    assert all(digest(REPO/name)==info['sha256'] for name,info in inventory.items())
    assert {p.relative_to(REPO).as_posix() for p in LOCAL.rglob('*') if p.is_file()}==set(inventory)
    (OUT/'archive-verification.json').write_text(json.dumps(proof,indent=2)+'\n')
    return manifest

def build_tables():
    selected=[]
    for wl in ('elephant','shuffle','datamining','websearch'):
        for row in records(OLD,wl):
            root=OLD
            if row['config']=='max-n1-w1+ha+hb':
                root=CORRECTED
                row=next(r for r in records(root,wl) if str(r['load'])==str(row['load']))
            selected.append(('1',root,wl,row))
    for tier,root in (('2',T2),('3',T3),('supplemental',SUP)):
        for file in root.glob('stoprotor/*/completion/runs.csv'):
            wl=file.parents[1].name
            selected += [(tier,root,wl,r) for r in records(root,wl) if r.get('result_origin')=='simulated']
    assert len(selected)==81
    rows=[];sizes=[];hops=[]
    for tier,root,wl,row in selected:
        row=dict(row,tier=tier,workload=wl,load=str(row['load']),
            source_root=root.relative_to(REPO).as_posix(),source_commit=read(root/'manifest.json')['source_commit'])
        row['cutoff_bytes']=30000000 if row['config'].endswith('-30MB') else (0 if wl=='shuffle' else 15000000)
        row['complete']=row['flows_unfinished']==0
        rows.append(row)
        for filename,collector in (('per_size.csv',sizes),('hops.csv',hops)):
            path=root/f'stoprotor/{wl}/completion/{filename}'
            if path.exists():
                data=pd.read_csv(path)
                data=data[(data.config==row['config'])&(data.load.astype(str)==row['load'])].copy()
                data['tier']=tier;data['workload']=wl;data['source_root']=row['source_root']
                data['source_commit']=row['source_commit'];collector.append(data)
    runs=pd.DataFrame(rows)
    for c in COUNTERS:runs[c]=pd.array(runs[c],dtype='Int64')
    assert not runs.duplicated(['workload','load','config']).any()
    runs.to_csv(OUT/'runs.csv',index=False)
    pd.concat(sizes,ignore_index=True).to_csv(OUT/'per_size.csv',index=False)
    pd.concat(hops,ignore_index=True).to_csv(OUT/'hops.csv',index=False)
    comparisons=[]
    for row in rows:
        if row['config'].startswith('opera'):continue
        name='opera-30MB' if row['cutoff_bytes']==30000000 else 'opera'
        base=next(r for r in rows if r['workload']==row['workload'] and r['load']==row['load'] and r['config']==name)
        control=row['cutoff_bytes']==30000000
        mean=row['lowlat_mean_ms'] if control else row['bulk_mean_ms']
        opera=base['lowlat_mean_ms'] if control else base['bulk_mean_ms']
        comparisons.append(dict(tier=row['tier'],workload=row['workload'],load=row['load'],config=row['config'],
            metric='all-flow mean' if control else 'bulk mean',opera_ms=opera,stoprotor_ms=mean,
            change_pct=100*(mean/opera-1) if row['complete'] else np.nan,
            flows=row['flows'],flows_done=row['flows_done'],flows_unfinished=row['flows_unfinished'],
            bulk_p99_ms=row['bulk_p99_ms'],opera_bulk_p99_ms=base['bulk_p99_ms'],
            bulk_max_ms=row['bulk_max_ms'],opera_bulk_max_ms=base['bulk_max_ms'],
            lowlat_p99_ms=row['lowlat_p99_ms'],opera_lowlat_p99_ms=base['lowlat_p99_ms'],
            termination_reason=row['termination_reason'],source_root=row['source_root'],source_commit=row['source_commit']))
    comp=pd.DataFrame(comparisons);assert len(comp)==69
    assert int(comp.flows_unfinished.sum())==14
    comp.to_csv(OUT/'comparisons.csv',index=False)
    lines=['# All StopRotor versus Opera comparisons','',
        'Mean bulk FCT in ms; the 30 MB Websearch control uses all-flow mean. Negative percentages mean faster. Corrected max results replace the original nine max runs. A censored mean excludes unfinished flows.','',
        '| Tier | Workload | Load | Rule | Opera ms | StopRotor ms | Change | Unfinished |',
        '|---|---|---|---|---:|---:|---:|---:|']
    for r in comp.itertuples():
        delta=f'{r.change_pct:+.2f}%' if not r.flows_unfinished else 'censored'
        lines.append(f'| {r.tier} | {r.workload} | {r.load} | {r.config} | {r.opera_ms:.3f} | {r.stoprotor_ms:.3f} | {delta} | {int(r.flows_unfinished)} |')
    (OUT/'COMPARISONS.md').write_text('\n'.join(lines)+'\n')
    shutil.copyfile(OLD/'stoprotor/connectivity/summary.csv',OUT/'connectivity.csv')
    return runs,comp

def plots(runs,comp):
    plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False})
    colors=['#2a78d6','#eb6834','#1baf7a','#eda100']
    configs=['sum-n1-w1+ha+hb','max-n1-w1+ha+hb','sum-n1-w2+ha+hb','max-n1-w2+ha+hb']
    fig,axes=plt.subplots(1,2,figsize=(11,4.5))
    for ax,wl,loads in zip(axes,['datamining','websearch'],[['10','25','40'],['1','5','10']]):
        for config,color,marker in zip(configs,colors,['s','^','o','D']):
            data=comp[(comp.workload==wl)&(comp.config==config)].copy()
            if data.empty:continue
            data['position']=data.load.map({load:i for i,load in enumerate(loads)})
            data=data.sort_values('position')
            ax.plot(data.position,data.stoprotor_ms/data.opera_ms,marker=marker,color=color,label=config,lw=1.5)
        ax.axhline(1,color='#333333',ls='--',label='Opera')
        ax.set_xticks(range(len(loads)),[f'{x}%' for x in loads]);ax.set_title(wl.title())
        ax.set_xlabel('Published input load');ax.set_ylabel('Bulk mean FCT / Opera');ax.grid(alpha=.2)
    handles,labels=axes[1].get_legend_handles_labels()
    fig.legend(handles,labels,loc='lower center',ncol=2,frameon=False)
    fig.tight_layout(rect=(0,.20,1,1));fig.savefig(OUT/'mixed_workloads.png',dpi=160);plt.close(fig)
    cases=[('elephant','matching-1perrack-100MB','Matching\n1 flow/rack'),('elephant','host-f75-100MB','Random hosts\n75% active'),
           ('elephant','rack-f100-100MB','Rack pairing\n6 flows/rack'),('elephant','matching-f100-100MB','Matching\n6 flows/rack'),('shuffle','100KB','Shuffle\n100 KB')]
    fig,ax=plt.subplots(figsize=(10,4.8));x=np.arange(len(cases));width=.24
    for j,(config,color) in enumerate(zip(configs[:3],colors)):
        values=[]
        for wl,load,_ in cases:
            z=comp[(comp.workload==wl)&(comp.load==load)&(comp.config==config)]
            values.append(float(z.iloc[0].stoprotor_ms/z.iloc[0].opera_ms) if len(z) else np.nan)
        ax.bar(x+(j-1)*width,values,width,color=color,label=config)
    ax.axhline(1,color='#333333',ls='--',label='Opera');ax.set_xticks(x,[c[2] for c in cases]);ax.set_ylim(0,1.3)
    ax.set_ylabel('Mean FCT / Opera');ax.grid(axis='y',alpha=.2);ax.legend(loc='lower center',bbox_to_anchor=(.5,-.39),ncol=2,frameon=False)
    fig.tight_layout();fig.savefig(OUT/'elephant_shuffle.png',dpi=160,bbox_inches='tight');plt.close(fig)
    names=['opera',*configs]
    source=runs[(runs.workload=='websearch')&(runs.load=='5')&(runs.cutoff_bytes==15000000)].set_index('config')
    fig,axes=plt.subplots(1,3,figsize=(12,4.5))
    for ax,metric,title in zip(axes,['bulk_mean_ms','bulk_p99_ms','bulk_max_ms'],['Bulk mean','Bulk p99','Worst bulk flow']):
        ax.bar(range(len(names)),[source.loc[n,metric] for n in names],color=['#444444',*colors])
        ax.set_xticks(range(len(names)),['Opera','Sum w1','Max w1','Sum w2','Max w2'],rotation=40,ha='right')
        ax.set_title(title);ax.set_ylabel('FCT (ms)');ax.grid(axis='y',alpha=.2)
    fig.suptitle('Websearch 5%: average and tail tradeoffs');fig.tight_layout();fig.savefig(OUT/'websearch_5_tails.png',dpi=160);plt.close(fig)
    fig,axes=plt.subplots(2,2,figsize=(12,8))
    rules=['sum-n1-w0.5+ha+hb','sum-n1-w2+ha+hb','sum-n2-w1+ha+hb','sum-n3-nobump+ha+hb','sum-n1-X15MB+ha+hb','sum-n1']
    for ax,wl in zip(axes.flat,['elephant','shuffle','datamining','websearch']):
        z=comp[(comp.tier=='2')&(comp.workload==wl)].set_index('config')
        for i,config in enumerate(rules):
            row=z.loc[config]
            if row.flows_unfinished:
                ax.text(i,.15,'Capped:\n14 unfinished',rotation=90,ha='center',va='bottom',fontsize=8)
            else:ax.bar(i,row.stoprotor_ms/row.opera_ms,color=colors[i%4])
        ax.axhline(1,color='#333333',ls='--');ax.set_xticks(range(6),['w0.5','w2','n2-w1','n3-no bump','X15MB','Naive'],rotation=25,ha='right')
        ax.set_title(wl.title());ax.set_ylabel('Bulk mean FCT / Opera');ax.set_ylim(0,3.3);ax.grid(axis='y',alpha=.2)
    fig.tight_layout();fig.savefig(OUT/'tier2_sweep.png',dpi=160);plt.close(fig)
    shutil.copyfile(OLD/'stoprotor/connectivity/hops_vs_n.png',OUT/'connectivity.png')

def main():
    assert not OUT.exists(),'Refusing to overwrite an existing publication package'
    OUT.mkdir(parents=True)
    runs,comp=build_tables();plots(runs,comp)
    archive=make_archive()
    runtime=[]
    for label,root in [('Tier 1 original',OLD),('Corrected max reruns',CORRECTED),('Tier 2',T2),('Tier 3 + supplemental',CONTROL)]:
        s=read(root/'status.json')
        runtime.append(dict(batch=label,elapsed_minutes=s['elapsed_s']/60,peak_memory_GiB=s['peak_memory_GiB'],
            peak_swap_GiB=s.get('peak_swap_GiB',0),oom_kills=s.get('oom_kills',0)))
    pd.DataFrame(runtime).to_csv(OUT/'runtime.csv',index=False)
    summary=dict(unique_cases=81,stoprotor_comparisons=69,full_simulations_executed=90,
        authoritative_max='Nine corrected max runs replace old max results in curated tables; both versions remain in raw archive.',
        input_sources={str(root.relative_to(REPO)):read(root/'manifest.json')['source_commit'] for root in (OLD,CORRECTED,T2,T3,SUP)},
        raw_files=len(archive['files']),raw_bytes=archive['raw_bytes'],archive_bytes=archive['compressed_bytes'],archive_parts=len(archive['parts']),
        new_tier2_capped_case='datamining@25 / sum-n3-nobump+ha+hb: 14 unfinished 1 GB flows',
        diagnostic_replay_plan_only='websearch-outlier-replay-preparation-20261206-v1; no new packet replay was run')
    (OUT/'provenance.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2))

if __name__=='__main__':main()
