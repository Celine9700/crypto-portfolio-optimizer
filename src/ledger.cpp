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

class Book {
  public:
    explicit Book(std::int64_t maintenance) : maintenance_(maintenance) {}

    void capital(std::int64_t amount) {
        cash_ = opening_ = start_ = Wide{amount} * kDollars8;
    }

    void value(int coin, std::int64_t spot, std::int64_t perp) {
        Holding& h = holdings_[coin];
        if (h.quantity != 0) {
            const Wide q = h.quantity;
            cash_ += q * (Wide{h.perp} - perp) * kPriceQuantity;  // futures gains are paid in cash
            day_[kSpot] += q * (Wide{spot} - h.spot) * kPriceQuantity;
            day_[kPerp] -= q * (Wide{perp} - h.perp) * kPriceQuantity;
        }
        h.spot = spot;
        h.perp = perp;
    }

    void fund(int coin, std::int64_t rate, std::int64_t mark) {
        const Wide paid = Wide{holdings_[coin].quantity} * rate * mark;
        cash_ += paid;
        wallet_ += paid;
        day_[kFunding] += paid;
    }

    void trade(int coin, std::int64_t quantity, std::int64_t spot, std::int64_t perp,
               const std::array<std::int64_t, 7>& rate) {
        value(coin, spot, perp);
        Holding& h = holdings_[coin];
        const Wide spot_traded = magnitude(quantity) * spot;
        const Wide perp_traded = magnitude(quantity) * perp;
        const std::array<Wide, 4> cost{spot_traded * rate[0] + perp_traded * rate[1],
                                       spot_traded * rate[2] + perp_traded * rate[3],
                                       spot_traded * rate[4] + perp_traded * rate[5],
                                       (spot_traded + perp_traded) * rate[6]};
        cash_ -= Wide{quantity} * spot * kPriceQuantity;
        for (std::size_t i = 0; i < cost.size(); ++i) {
            cash_ -= cost[i];
            day_[kFee + i] -= cost[i];
        }
        traded_ += (spot_traded + perp_traded) * kPriceQuantity;
        h.quantity += quantity;
        if (h.quantity < 0) throw std::runtime_error("a holding went negative");
    }

    void close(std::int64_t time) {
        Wide explained = 0;
        for (const Wide part : day_) explained += part;
        const Wide equity = this->equity();
        if (equity - opening_ != explained) throw std::runtime_error("the books do not balance");
        total_ += explained;
        if (equity - start_ != total_) throw std::runtime_error("the running total does not balance");
        std::cout << "D " << time << ' ' << text(equity);
        for (const Wide part : day_) std::cout << ' ' << text(part);
        std::cout << ' ' << text(traded_) << ' ' << text(held_) << ' ' << shortfalls_ << ' ' << text(top_up_) << '\n';
        opening_ = equity;
        day_.fill(0);
        traded_ = top_up_ = 0;
        shortfalls_ = 0;
    }

    void reset() {
        wallet_ = cash_;
        held_ = 0;
        for (auto& [coin, h] : holdings_) {
            h.reset = h.mark = h.perp;
            held_ += Wide{h.quantity} * h.spot * kPriceQuantity;
        }
    }

    void mark(int coin, std::int64_t price) { holdings_[coin].mark = price; }

    // All coins are assumed to touch their hourly high together, which overstates the need for collateral.
    void check() {
        Wide left = wallet_;
        Wide needed = 0;
        for (const auto& [coin, h] : holdings_) {
            left += Wide{h.quantity} * (Wide{h.reset} - h.mark) * kPriceQuantity;
            needed += Wide{h.quantity} * h.mark * maintenance_;
        }
        if (left < needed) {
            ++shortfalls_;
            top_up_ += needed - left;
            wallet_ += needed - left;  // the owner sends exactly what is missing
        }
    }

  private:
    Wide equity() const {
        Wide sum = cash_;
        for (const auto& [coin, h] : holdings_) sum += Wide{h.quantity} * h.spot * kPriceQuantity;
        return sum;
    }

    std::map<int, Holding> holdings_;
    std::array<Wide, kSources> day_{};
    Wide cash_ = 0, start_ = 0, opening_ = 0, total_ = 0, traded_ = 0, held_ = 0, wallet_ = 0, top_up_ = 0;
    std::int64_t maintenance_;
    int shortfalls_ = 0;
};

std::int64_t number(std::istringstream& fields) {
    std::string token;
    if (!(fields >> token)) throw std::runtime_error("missing field");
    std::int64_t value = 0;
    const auto [end, error] = std::from_chars(token.data(), token.data() + token.size(), value);
    if (error != std::errc{} || end != token.data() + token.size()) throw std::runtime_error("bad number " + token);
    return value;
}

void replay(std::istream& input, Book& book) {
    std::string line;
    std::int64_t last = 0;
    while (std::getline(input, line)) {
        std::istringstream fields(line);
        char kind = 0;
        fields >> kind;
        if (kind == 'C') {
            book.capital(number(fields));
            continue;
        }
        const std::int64_t time = number(fields);
        if (time < last) throw std::runtime_error("records are out of order");
        last = time;
        if (kind == 'E') { book.close(time); continue; }
        if (kind == 'R') { book.reset(); continue; }
        if (kind == 'H') { book.check(); continue; }
        const int coin = static_cast<int>(number(fields));
        if (kind == 'V') {
            const auto spot = number(fields);
            book.value(coin, spot, number(fields));
        } else if (kind == 'F') {
            const auto rate = number(fields);
            book.fund(coin, rate, number(fields));
        } else if (kind == 'M') {
            book.mark(coin, number(fields));
        } else if (kind == 'T') {
            const auto quantity = number(fields);
            const auto spot = number(fields);
            const auto perp = number(fields);
            std::array<std::int64_t, 7> rates{};
            for (auto& rate : rates) rate = number(fields);
            book.trade(coin, quantity, spot, perp, rates);
        } else {
            throw std::runtime_error("unknown record " + line);
        }
    }
}

}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc != 3) throw std::runtime_error("usage: ledger events.txt maintenance_rate_in_1e-8");
        std::ifstream input(argv[1]);
        if (!input) throw std::runtime_error("cannot open the event file");
        Book book(std::strtoll(argv[2], nullptr, 10));
        replay(input, book);
        std::cout.flush();
    } catch (const std::exception& error) {
        std::cerr << "ledger: " << error.what() << '\n';
        return 1;
    }
    return 0;
}
