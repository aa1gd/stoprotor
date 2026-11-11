#include "rotorlbCore.h"

#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <string>

namespace rotorsim::rlb {

Vec
fairshare1(const Vec& v0, double alloc)
{
    // v=v0; velem=v>0; Nelem=sum(velem);
    Vec    v = v0;
    size_t n = v.size();
    std::vector<bool> velem(n);
    int nelem = 0;
    for ( size_t i = 0; i < n; i++ ) {
        velem[i] = v[i] > 0;
        nelem += velem[i];
    }
    if ( nelem != 0 ) {
        while ( true ) {
            double f = alloc / nelem;                 // fairshare allocation
            for ( size_t i = 0; i < n; i++ )          // v=v-f*velem
                if ( velem[i] ) v[i] -= f;
            double vmin = *std::min_element(v.begin(), v.end());
            if ( vmin < 0 ) {                         // some elements were overserved
                alloc = 0;
                for ( size_t i = 0; i < n; i++ )
                    if ( v[i] < 0 ) {
                        alloc += -v[i];               // alloc=-1*sum(v(elemtemp))
                        v[i] = 0;
                    }
                nelem = 0;
                for ( size_t i = 0; i < n; i++ ) {
                    velem[i] = v[i] > 0;
                    nelem += velem[i];
                }
                if ( nelem == 0 ) break;
            }
            else {
                break;                                // no elements were overserved
            }
        }
    }
    Vec served(n);
    for ( size_t i = 0; i < n; i++ )
        served[i] = v0[i] - v[i];
    return served;
}

namespace {
double
rowSum(const Vec& v)
{
    double s = 0;
    for ( double x : v )
        s += x;
    return s;
}
} // namespace

Mat
allocate(const Mat& offers, const Vec& cap, const Vec& ownL, const Vec& ownNsum, double linkcap, double tol)
{
    const size_t ncon = offers.size();
    const size_t n    = ownL.size();

    // bufferavail=linkcap*ones(1,N)-(queues{c,1}+sum(queues{c,2})); bufferavail(bufferavail<0)=0;
    Vec bufferavail(n);
    for ( size_t j = 0; j < n; j++ ) {
        bufferavail[j] = linkcap - (ownL[j] + ownNsum[j]);
        if ( bufferavail[j] < 0 ) bufferavail[j] = 0;
    }
    // remove any offers where buffer = 0
    Mat offer = offers;
    for ( size_t j = 0; j < n; j++ )
        if ( bufferavail[j] == 0 )
            for ( size_t d = 0; d < ncon; d++ )
                offer[d][j] = 0;

    Mat offerscl(ncon);
    for ( size_t d = 0; d < ncon; d++ )
        offerscl[d] = fairshare1(offer[d], cap[d]);

    Mat  alloc(ncon, Vec(n, 0.0));
    long iterations = 0;
    while ( true ) {
        // Safety net: the reference has no bound; never hang a simulation silently.
        if ( ++iterations > kMaxAllocateIterations )
            throw std::runtime_error("rlb::allocate did not converge after " + std::to_string(kMaxAllocateIterations) +
                                     " iterations (ncon=" + std::to_string(ncon) + ")");
        // slices=find(sum(offerscl)>0)  (column sums; same as offerscl>0 when Ncon==1)
        std::vector<size_t> slices;
        for ( size_t j = 0; j < n; j++ ) {
            double colsum = 0;
            for ( size_t d = 0; d < ncon; d++ )
                colsum += offerscl[d][j];
            if ( colsum > 0 ) slices.push_back(j);
        }
        if ( slices.empty() ) break;

        for ( size_t j : slices ) {
            Vec col(ncon);
            for ( size_t d = 0; d < ncon; d++ )
                col[d] = offerscl[d][j];
            Vec temp = fairshare1(col, bufferavail[j]);
            bufferavail[j] = std::round((bufferavail[j] - rowSum(temp)) / tol) * tol;
            for ( size_t d = 0; d < ncon; d++ )
                alloc[d][j] += temp[d];
        }
        // offerscl=offer-alloc;
        for ( size_t d = 0; d < ncon; d++ )
            for ( size_t j = 0; j < n; j++ )
                offerscl[d][j] = offer[d][j] - alloc[d][j];
        // remove any offers where buffer <= 0
        for ( size_t j = 0; j < n; j++ )
            if ( bufferavail[j] <= 0 )
                for ( size_t d = 0; d < ncon; d++ )
                    offerscl[d][j] = 0;
        // offerscl(d,:)=fairshare1(offerscl(d,:),R(...)-sum(alloc(d,:)));
        // DEVIATION (docs/deviations.md #5): a residual sender capacity below `tol` is treated
        // as 0. In RotorLB.m a floating-point residue (e.g. 1.5e-11 B of a 112.5 kB circuit) is
        // re-offered forever, because the extra allocation it produces is below the ULP of
        // sum(alloc(d,:)), so the residue never shrinks (infinite loop, reproduced in Octave).
        // The authors already quantize bufferavail with `tol` for the same reason.
        for ( size_t d = 0; d < ncon; d++ ) {
            double residual = cap[d] - rowSum(alloc[d]);
            if ( residual < tol ) residual = 0;
            offerscl[d] = fairshare1(offerscl[d], residual);
        }
    }
    return alloc;
}

} // namespace rotorsim::rlb
