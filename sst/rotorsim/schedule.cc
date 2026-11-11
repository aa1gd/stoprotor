#include "schedule.h"

#include <algorithm>
#include <fstream>
#include <sstream>
#include <stdexcept>

namespace rotorsim {

const char*
toString(CircuitState s)
{
    switch ( s ) {
    case CircuitState::ACTIVE:
        return "ACTIVE";
    case CircuitState::RECONFIGURING:
        return "RECONFIGURING";
    case CircuitState::STOPPED:
        return "STOPPED";
    }
    return "?";
}

namespace {

// Next non-empty, non-comment line split into tokens; false at EOF.
bool
nextTokens(std::istream& in, std::vector<std::string>& tok, int& lineno)
{
    std::string line;
    while ( std::getline(in, line) ) {
        lineno++;
        auto hash = line.find('#');
        if ( hash != std::string::npos ) line.erase(hash);
        std::istringstream ss(line);
        tok.clear();
        std::string t;
        while ( ss >> t )
            tok.push_back(t);
        if ( !tok.empty() ) return true;
    }
    return false;
}

[[noreturn]] void
fail(const std::string& path, int lineno, const std::string& msg)
{
    throw std::runtime_error(path + ":" + std::to_string(lineno) + ": " + msg);
}

long long
toInt(const std::string& path, int lineno, const std::string& s)
{
    try {
        size_t used = 0;
        long long v = std::stoll(s, &used);
        if ( used != s.size() ) throw std::invalid_argument(s);
        return v;
    }
    catch ( const std::exception& ) {
        fail(path, lineno, "expected an integer, got '" + s + "'");
    }
}

// Floored division / modulo (correct for negative numerators).
int64_t
floorDiv(int64_t a, int64_t b)
{
    int64_t q = a / b;
    if ( (a % b != 0) && ((a < 0) != (b < 0)) ) q--;
    return q;
}

} // namespace

Schedule
Schedule::load(const std::string& path)
{
    std::ifstream in(path);
    if ( !in ) throw std::runtime_error("cannot open schedule file: " + path);

    Schedule sch;
    std::vector<std::string> tok;
    int lineno = 0;

    if ( !nextTokens(in, tok, lineno) || tok.size() != 2 || tok[0] != "rotorsim-schedule" || tok[1] != "1" )
        fail(path, lineno, "first line must be 'rotorsim-schedule 1'");
    if ( !nextTokens(in, tok, lineno) || tok.size() != 2 || tok[0] != "racks" )
        fail(path, lineno, "expected 'racks <n>'");
    sch.num_racks_ = static_cast<int>(toInt(path, lineno, tok[1]));
    if ( sch.num_racks_ < 2 ) fail(path, lineno, "need at least 2 racks");
    if ( !nextTokens(in, tok, lineno) || tok.size() != 2 || tok[0] != "switches" )
        fail(path, lineno, "expected 'switches <n>'");
    int nsw = static_cast<int>(toInt(path, lineno, tok[1]));
    if ( nsw < 1 ) fail(path, lineno, "need at least 1 switch");

    for ( int s = 0; s < nsw; s++ ) {
        if ( !nextTokens(in, tok, lineno) || tok.size() != 10 || tok[0] != "switch" || tok[2] != "dwell_ns" ||
             tok[4] != "reconfig_ns" || tok[6] != "offset_ns" || tok[8] != "matchings" )
            fail(path, lineno,
                "expected 'switch <id> dwell_ns <D> reconfig_ns <r> offset_ns <o> matchings <k>'");
        SwitchSchedule sw;
        sw.id = static_cast<int>(toInt(path, lineno, tok[1]));
        if ( sw.id != s ) fail(path, lineno, "switches must be listed in order 0,1,2,...");
        long long dwell = toInt(path, lineno, tok[3]);
        long long rec   = toInt(path, lineno, tok[5]);
        long long off   = toInt(path, lineno, tok[7]);
        long long k     = toInt(path, lineno, tok[9]);
        if ( dwell <= 0 || rec < 0 || rec >= dwell ) fail(path, lineno, "need dwell_ns > reconfig_ns >= 0");
        if ( k < 1 ) fail(path, lineno, "need at least 1 matching per switch");
        sw.dwell_ps    = static_cast<uint64_t>(dwell) * 1000;
        sw.reconfig_ps = static_cast<uint64_t>(rec) * 1000;
        sw.offset_ps   = off * 1000;

        for ( long long m = 0; m < k; m++ ) {
            if ( !nextTokens(in, tok, lineno) ) fail(path, lineno, "unexpected end of file in matchings");
            if ( static_cast<int>(tok.size()) != sch.num_racks_ )
                fail(path, lineno, "matching must list one peer per rack");
            std::vector<int> peer(sch.num_racks_);
            for ( int r = 0; r < sch.num_racks_; r++ ) {
                peer[r] = static_cast<int>(toInt(path, lineno, tok[r]));
                if ( peer[r] < -1 || peer[r] >= sch.num_racks_ || peer[r] == r )
                    fail(path, lineno, "peer of rack " + std::to_string(r) + " out of range or self");
            }
            for ( int r = 0; r < sch.num_racks_; r++ )
                if ( peer[r] >= 0 && peer[peer[r]] != r )
                    fail(path, lineno,
                        "matching is not symmetric: rack " + std::to_string(r) + " -> " + std::to_string(peer[r]) +
                            " but not back");
            sw.matchings.push_back(std::move(peer));
        }
        sch.switches_.push_back(std::move(sw));
    }
    if ( nextTokens(in, tok, lineno) ) fail(path, lineno, "unexpected trailing content");
    return sch;
}

Phase
Schedule::phaseAt(int s, uint64_t t_ps) const
{
    const SwitchSchedule& sw = switches_.at(s);
    const int64_t D   = static_cast<int64_t>(sw.dwell_ps);
    const int64_t rel = static_cast<int64_t>(t_ps) - sw.offset_ps;
    const int64_t q   = floorDiv(rel, D);
    const int64_t pos = rel - q * D;
    const int64_t k   = static_cast<int64_t>(sw.matchings.size());
    const int64_t dwell_start = static_cast<int64_t>(t_ps) - pos;
    const int64_t active_len  = D - static_cast<int64_t>(sw.reconfig_ps);

    Phase p;
    p.matching = static_cast<int>(((q % k) + k) % k);
    if ( pos < active_len ) {
        p.state    = CircuitState::ACTIVE;
        p.start_ps = static_cast<uint64_t>(std::max<int64_t>(dwell_start, 0));
        p.end_ps   = static_cast<uint64_t>(dwell_start + active_len);
    }
    else {
        p.state    = CircuitState::RECONFIGURING;
        p.start_ps = static_cast<uint64_t>(std::max<int64_t>(dwell_start + active_len, 0));
        p.end_ps   = static_cast<uint64_t>(dwell_start + D);
    }
    return p;
}

int
Schedule::peerAt(int s, int rack, uint64_t t_ps) const
{
    Phase p = phaseAt(s, t_ps);
    if ( p.state != CircuitState::ACTIVE ) return -1;
    return switches_.at(s).matchings.at(p.matching).at(rack);
}

} // namespace rotorsim
