#include "rlbInt.h"

#include <algorithm>

namespace rotorsim::rlb {

IVec
fairshare1d(IVec input, int cap1, bool extra, std::mt19937& rng)
{
    IVec sent  = input;
    int  nelem = 0;
    for ( int v : input )
        if ( v > 0 ) nelem++;
    if ( nelem != 0 ) {
        bool cont = true;
        while ( cont ) {
            const int f   = cap1 / nelem; // compute the fair share
            int       min = 0;
            for ( int& v : input ) {
                if ( v > 0 ) {
                    v -= f;
                    if ( v < 0 ) min = v;
                }
            }
            cap1 -= f * nelem;
            if ( min < 0 ) { // some elements got overserved
                for ( int& v : input )
                    if ( v < 0 ) {
                        cap1 += -v;
                        v = 0;
                    }
                nelem = 0;
                for ( int v : input )
                    if ( v > 0 ) nelem++;
                if ( nelem == 0 ) cont = false;
            }
            else {
                cont = false;
            }
        }
    }
    nelem = 0;
    for ( int v : input )
        if ( v > 0 ) nelem++;
    if ( nelem != 0 && cap1 > 0 && extra ) {
        while ( cap1 > 0 ) {
            std::vector<int> inds; // queue indices that still want packets
            for ( size_t i = 0; i < input.size(); i++ )
                if ( input[i] > 0 ) inds.push_back(static_cast<int>(i));
            if ( inds.empty() ) break;
            const int ind = std::uniform_int_distribution<int>(0, static_cast<int>(inds.size()) - 1)(rng);
            input[inds[ind]]--;
            cap1--;
        }
    }
    for ( size_t i = 0; i < input.size(); i++ )
        sent[i] -= input[i];
    return sent;
}

namespace {
IMat
zeros(size_t r, size_t c)
{
    return IMat(r, IVec(c, 0));
}
} // namespace

IMat
fairshare2d(IMat input, const IVec& cap0, const IVec& cap1, std::mt19937& rng)
{
    const size_t R = input.size(), C = R ? input[0].size() : 0;
    IMat         sent = zeros(R, C);
    auto count = [&] {
        int n = 0;
        for ( auto& row : input )
            for ( int v : row )
                if ( v > 0 ) n++;
        return n;
    };
    int nelem = count();
    for ( int iter = 0; nelem != 0 && iter < 5; iter++ ) {
        IMat tmp = zeros(R, C);
        for ( size_t i = 0; i < R; i++ ) {
            int prev = 0;
            for ( size_t j = 0; j < C; j++ )
                prev += sent[i][j];
            tmp[i] = fairshare1d(input[i], cap0[i] - prev, true, rng);
        }
        for ( size_t j = 0; j < C; j++ ) {
            int  prev = 0;
            IVec col;
            for ( size_t i = 0; i < R; i++ ) {
                prev += sent[i][j];
                col.push_back(tmp[i][j]);
            }
            col = fairshare1d(col, cap1[j] - prev, true, rng);
            for ( size_t i = 0; i < R; i++ )
                tmp[i][j] = col[i];
        }
        for ( size_t i = 0; i < R; i++ )
            for ( size_t j = 0; j < C; j++ ) {
                sent[i][j] += tmp[i][j];
                input[i][j] = std::max(0, input[i][j] - tmp[i][j]);
            }
        for ( size_t j = 0; j < C; j++ ) { // exhausted columns
            int remain = cap1[j];
            for ( size_t i = 0; i < R; i++ )
                remain -= sent[i][j];
            if ( remain <= 0 )
                for ( size_t i = 0; i < R; i++ )
                    input[i][j] = 0;
        }
        for ( size_t i = 0; i < R; i++ ) { // exhausted rows
            int remain = cap0[i];
            for ( size_t j = 0; j < C; j++ )
                remain -= sent[i][j];
            if ( remain <= 0 )
                for ( size_t j = 0; j < C; j++ )
                    input[i][j] = 0;
        }
        nelem = count();
    }
    return sent;
}

IMat
fairshare2d_2(IMat input, int cap0, const IVec& cap1, std::mt19937& rng)
{
    const size_t R = input.size(), C = R ? input[0].size() : 0;
    IMat         sent = zeros(R, C);
    auto count = [&] {
        int n = 0;
        for ( auto& row : input )
            for ( int v : row )
                if ( v > 0 ) n++;
        return n;
    };
    int nelem = count();
    for ( int iter = 0; nelem != 0 && iter < 5; iter++ ) {
        IVec all;
        int  prev = 0;
        for ( size_t i = 0; i < R; i++ )
            for ( size_t j = 0; j < C; j++ ) {
                prev += sent[i][j];
                all.push_back(input[i][j]);
            }
        all = fairshare1d(all, cap0 - prev, true, rng);
        IMat tmp = zeros(R, C);
        for ( size_t i = 0, k = 0; i < R; i++ )
            for ( size_t j = 0; j < C; j++ )
                tmp[i][j] = all[k++];
        for ( size_t j = 0; j < C; j++ ) {
            int  prevc = 0;
            IVec col;
            for ( size_t i = 0; i < R; i++ ) {
                prevc += sent[i][j];
                col.push_back(tmp[i][j]);
            }
            col = fairshare1d(col, cap1[j] - prevc, true, rng);
            for ( size_t i = 0; i < R; i++ )
                tmp[i][j] = col[i];
        }
        for ( size_t i = 0; i < R; i++ )
            for ( size_t j = 0; j < C; j++ ) {
                sent[i][j] += tmp[i][j];
                input[i][j] = std::max(0, input[i][j] - tmp[i][j]);
            }
        for ( size_t j = 0; j < C; j++ ) {
            int remain = cap1[j];
            for ( size_t i = 0; i < R; i++ )
                remain -= sent[i][j];
            if ( remain <= 0 )
                for ( size_t i = 0; i < R; i++ )
                    input[i][j] = 0;
        }
        int remain = cap0;
        for ( size_t i = 0; i < R; i++ )
            for ( size_t j = 0; j < C; j++ )
                remain -= sent[i][j];
        if ( remain <= 0 ) break;
        nelem = count();
    }
    return sent;
}

} // namespace rotorsim::rlb
