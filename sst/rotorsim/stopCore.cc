#include "stopCore.h"

#include <algorithm>
#include <stdexcept>

namespace rotorsim::stop {

Params
parseKind(const std::string& kind, Params p)
{
    if ( kind == "none" ) p.kind = Kind::NONE;
    else if ( kind == "script" ) p.kind = Kind::SCRIPT;
    else if ( kind == "leftover" ) p.kind = Kind::LEFTOVER;
    else throw std::runtime_error("unknown stop policy '" + kind + "' (none | script | leftover)");
    return p;
}

bool
Policy::eligible(const SwitchView& v) const
{
    const double l = leftover(v);
    return l > 0 && l >= p_.min_leftover && l >= p_.wait_weight * v.waiting;
}

Outcome
Policy::decide(const std::vector<SwitchView>& switches) const
{
    Outcome out;
    if ( p_.kind == Kind::NONE ) {
        for ( const auto& v : switches )
            if ( v.due ) out.due.push_back({ v.id, false, false, 0, "none" });
        return out;
    }
    if ( p_.kind == Kind::SCRIPT ) {
        for ( const auto& v : switches )
            if ( v.due ) {
                const bool h = v.id == p_.script_switch && v.boundary_ps >= p_.script_from_ps &&
                               v.boundary_ps < p_.script_until_ps;
                out.due.push_back({ v.id, h, h, 0, h ? "script" : "not scripted" });
            }
        return out;
    }

    // LEFTOVER: slots in use = held switches that keep their hold (not releasing).
    std::vector<const SwitchView*> held;
    for ( const auto& v : switches )
        if ( v.held && !v.releasing ) held.push_back(&v);
    int used = static_cast<int>(held.size());
    // At most one bump in progress: a bumped switch stays held until its own boundary (holds are
    // whole dwells), so allowing more would let a chain of bumps hold every switch. With this
    // rule at most max_stopped + 1 switches are held, and the extra one for less than one dwell.
    bool bumping = false;
    for ( const auto& v : switches )
        if ( v.held && v.releasing ) bumping = true;

    std::vector<const SwitchView*> due;
    for ( const auto& v : switches )
        if ( v.due ) due.push_back(&v);
    // Highest score first; ties by switch id (deterministic).
    std::stable_sort(due.begin(), due.end(), [this](const SwitchView* a, const SwitchView* b) {
        const bool ea = eligible(*a), eb = eligible(*b);
        if ( ea != eb ) return ea;
        const double sa = score(*a), sb = score(*b);
        if ( sa != sb ) return sa > sb;
        return a->id < b->id;
    });

    for ( const SwitchView* v : due ) {
        Decision d { v->id, false, eligible(*v), score(*v), "" };
        if ( v->releasing ) d.why = "released (bumped)";
        else if ( !d.eligible ) {
            const double l = leftover(*v);
            d.why = l <= 0 ? "no leftover" : (l < p_.min_leftover ? "below X" : "waiting traffic");
        }
        else if ( used < p_.max_stopped ) {
            d.hold = true;
            d.why  = "slot free";
            used++;
        }
        else if ( p_.preempt && bumping ) d.why = "slots full (bump in progress)";
        else if ( p_.preempt ) {
            // Bump the weakest held switch, if this one outranks it.
            auto weakest = std::min_element(held.begin(), held.end(), [this](const SwitchView* a, const SwitchView* b) {
                const double sa = score(*a), sb = score(*b);
                return sa != sb ? sa < sb : a->id > b->id;
            });
            if ( weakest != held.end() && score(**weakest) < d.score ) {
                d.hold = true;
                d.why  = "bumped switch " + std::to_string((*weakest)->id);
                out.release.push_back((*weakest)->id);
                held.erase(weakest);
                bumping = true;
            }
            else d.why = "slots full";
        }
        else d.why = "slots full";
        out.due.push_back(d);
    }
    return out;
}

} // namespace rotorsim::stop
