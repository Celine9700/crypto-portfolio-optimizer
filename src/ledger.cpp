// Replays a file of prices, trades and funding for a book that is long spot and short the same quantity of perpetual.
//
// Every amount is a whole number of 1e-22 dollars held in 128 bits, so nothing is ever rounded:
//   quantity 1e-6 contract units, price 1e-8 dollars, rate 1e-8.
// The book is kept twice. The account moves cash. The explanation adds up spot, perpetual, funding and costs.
// The program stops with an error if the two ever differ.
//
// Records, in time order (all fields are integers):
//   C capital                                   opening cash, 1e-8 dollars
//   V time coin spot perp                       value the holding at new prices
//   F time coin rate mark                       funding settlement on the quantity held
//   E time                                      close the day and print it
//   T time coin quantity spot perp + 7 rates    trade: spot fee, perp fee, spot spread, perp spread, spot impact,
//                                               perp impact, exit penalty (charged on both legs)
//   R time                                      reset the futures wallet to all free cash (after the day's trades)
//   M time coin mark                            highest mark price of the coin in the hour
//   H time                                      check the futures wallet against the maintenance requirement
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>

namespace {

__extension__ typedef __int128 Wide;

constexpr Wide kPriceQuantity = 100'000'000;        // 1e-14 dollars to 1e-22
constexpr Wide kDollars8 = 100'000'000'000'000;     // 1e-8 dollars to 1e-22

std::string text(Wide value) {
    if (value == 0) return "0";
    const bool negative = value < 0;
    std::string digits;
    while (value != 0) {
        const int digit = static_cast<int>(value % 10);
        digits.push_back(static_cast<char>('0' + (digit < 0 ? -digit : digit)));
        value /= 10;
    }
    if (negative) digits.push_back('-');
    std::reverse(digits.begin(), digits.end());
    return digits;
}

Wide magnitude(Wide value) { return value < 0 ? -value : value; }

struct Holding {
    std::int64_t quantity = 0;
    std::int64_t spot = 0;   // latest valuation prices
    std::int64_t perp = 0;
    std::int64_t mark = 0;   // latest hourly high of the mark price
    std::int64_t reset = 0;  // perpetual price when the futures wallet was last reset
};

enum Source { kSpot, kPerp, kFunding, kFee, kSpread, kImpact, kPenalty, kSources };

}  // namespace
