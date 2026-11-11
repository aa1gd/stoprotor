// Tiny JSON-lines writer for trace output (format: docs/trace-format.md).
#ifndef ROTORSIM_JSONL_H
#define ROTORSIM_JSONL_H

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <string>
#include <vector>

namespace rotorsim::json {

inline std::string
num(double x)
{
    if ( !std::isfinite(x) ) return "null";
    if ( x == 0 ) return "0";
    char buf[32];
    std::snprintf(buf, sizeof buf, "%.15g", x);
    return buf;
}

inline std::string
num(int64_t x)
{
    return std::to_string(x);
}

inline std::string
num(uint64_t x)
{
    return std::to_string(x);
}

inline std::string
num(int x)
{
    return std::to_string(x);
}

inline std::string
str(const std::string& s)
{
    return "\"" + s + "\""; // trace strings are fixed identifiers; no escaping needed
}

inline std::string
arr(const std::vector<double>& v)
{
    std::string s = "[";
    for ( size_t i = 0; i < v.size(); i++ )
        s += (i ? "," : "") + num(v[i]);
    return s + "]";
}

inline std::string
mat(const std::vector<std::vector<double>>& m)
{
    std::string s = "[";
    for ( size_t i = 0; i < m.size(); i++ )
        s += (i ? "," : "") + arr(m[i]);
    return s + "]";
}

// One JSON object per line, opened lazily.
class Writer
{
public:
    void open(const std::string& path) { f_.open(path); }
    bool isOpen() const { return f_.is_open(); }
    // `body` = comma-separated "key":value pairs; the writer adds braces and t_ps.
    void write(uint64_t t_ps, const std::string& body)
    {
        if ( f_.is_open() ) f_ << "{\"t_ps\":" << t_ps << "," << body << "}\n";
    }

private:
    std::ofstream f_;
};

} // namespace rotorsim::json

#endif
