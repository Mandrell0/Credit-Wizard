# Example high yield portfolio: where each figure comes from

`example_holdings.csv` is the example the portfolio function loads when the team ticks
**Use the example high yield portfolio** in the left column. It is for trying the function, not advice.

## What is real and what is made up

| Column | Real or example | Source |
|---|---|---|
| Company, Ticker, Bond, Coupon, Maturity | Real | Issuer press releases and filings; TradingView's public bond pages |
| CUSIP | Real | TradingView's public FINRA bond pages (the CUSIP field) or the ISIN shown there (CUSIP = ISIN characters 3 to 11). Every check digit verified. Several are the Regulation S line of the same 144A deal |
| Rating | Real, as publicly shown | S&P rating on the bond as shown on TradingView's public bond list for the issuer (page copies dated Sep to Dec 2026). Ratings change: check before relying on one |
| Industry | Example grouping | The five sectors asked for: Industrials, Energy, Healthcare, Consumer, TMT |
| Par held ($) | **Example** | $100,000 per bond, $2.0 million in all |
| Purchase date | **Example** | Spread from January to October 2026: made up, not real trades |
| Purchase price | **Example** | Made up (94 to 106). When the app gets FINRA trades for the bond, it uses FINRA's price within 10 days of the purchase date instead |
| Price now | Left empty | FINRA's trades when the app can get them (asked automatically for the example). Otherwise the bond follows a **made-up example price path** (`example_price_paths.csv`: the made-up price it ends at today, with a repeatable weekly wiggle from the purchase price). Made-up prices are marked † on screen and are used only for this example, never for the team's own holdings |
| Analyst | Placeholder | Firstname Lastname |
| Call schedule, Confirmed earnings date | Left empty | Fill from each indenture and the company's announcements |

No Bloomberg data and nothing copied from licensed sources. No real prices are stored here: `example_price_paths.csv` holds made-up end prices only.

## The bonds

Each is a Rule 144A offering (with a Regulation S line), issued by a company whose stock is publicly traded or by its subsidiary.

| Sector | Bond | CUSIP | S&P (Moody's where shown) | 144A shown by |
|---|---|---|---|---|
| Industrials | XPO 7.125% Senior Notes due 6/1/2031 | U9840LAB1 | BB (Ba2) | RegS line of the 2023 private offering |
| Industrials | Builders FirstSource 6.375% Senior Notes due 3/1/2034 | U08985AP5 | BB- (Ba2) | RegS line, Feb 2024 offering |
| Industrials | TransDigm 6.375% Notes due 5/31/2033 | U8936PBF9 | B | RegS line |
| Industrials | United Rentals (North America) 6.000% Senior Notes due 12/15/2029 | 911365BQ6 | BBB- | Listed as the 144A line |
| Energy | Venture Global Plaquemines LNG 6.125% Senior Secured Notes due 12/15/2030 | U91913AE0 | BB+ (Ba2) | RegS line, Dec 2025 issue |
| Energy | Antero Midstream 6.625% Senior Notes due 2/1/2032 | U0018YAE2 | BB+ | RegS line |
| Energy | Kinetik 5.875% Senior Notes due 6/15/2030 | 49461MAA8 | BB+ | June 2022 private offering (initial purchasers) |
| Energy | Transocean 8.250% Senior Notes due 5/15/2029 | G90073AL4 | B | April 2024 private offering |
| Healthcare | DaVita 6.875% Senior Notes due 9/1/2032 | U23888AH0 | BB- (Ba3) | Aug 2024 pricing release: Rule 144A and Reg S |
| Healthcare | Tenet 5.500% First Lien Senior Secured Notes due 11/15/2032 | U88030BQ0 | BB+ (Ba2) | Nov 2025 pricing release: Rule 144A and Reg S |
| Healthcare | Acadia Healthcare 5.000% Senior Notes due 4/15/2029 | U00434AH0 | B+ (B1) | RegS line |
| Healthcare | Charles River Laboratories 4.250% Senior Notes due 5/1/2028 | U14144AB2 | BB (Ba2) | RegS line |
| Consumer | Post Holdings 6.250% Senior Notes due 10/15/2034 | 737446AX2 | B+ (B2) | March 2026 add-on pricing release: Rule 144A and Reg S |
| Consumer | Performance Food Group 6.125% Senior Notes due 9/15/2032 | 71376LAG5 | BB | Sep 2024 pricing release: Rule 144A and Reg S |
| Consumer | Caesars Entertainment 6.500% Senior Secured Notes due 2/15/2032 | U1230PAC5 | BB- (B1) | RegS line, Feb 2024 issue |
| Consumer | US Foods 5.750% Senior Notes due 4/15/2033 | U90375AG8 | BB+ (Ba2) | RegS line |
| TMT | Sirius XM Radio 5.875% Senior Notes due 4/15/2032 | U8276BAA0 | BB+ | Feb 2026 offering: Rule 144A and Reg S |
| TMT | CCO Holdings (Charter) 7.000% Senior Notes due 2/1/2033 | U12501BS7 | BB- (B1) | RegS line |
| TMT | Gen Digital 6.250% Senior Notes due 4/1/2033 | 668771AM0 | BB- (B1) | Listed as the 144A line |
| TMT | CoreWeave 9.000% Senior Notes due 2/1/2031 | U2069EAB6 | B (B1) | RegS line |

## Public pages used

- TradingView issuer bond lists (coupon, maturity, amount outstanding, ratings shown): `https://www.tradingview.com/symbols/<EXCHANGE>-<TICKER>/bonds/`
  for XPO, DVA, THC, ACHC, VG, RIG, POST, PFGC, AM, CZR, SIRI, CRWV, CHTR, GEN, USFD, TDG, URI, CRL, KNTK, BLDR
- TradingView FINRA bond pages (CUSIP): FINRA-DVA5876396, FINRA-BLDR5761634, FINRA-VGPP6253357, FINRA-CZR5740551,
  FINRA-ACHC5055371, FINRA-CRL4900987, FINRA-PFGC5886405
- Kinetik ISIN US49461MAA80: https://divvydiary.com/kinetik-holdings-lp-5-875-22-30-US49461MAA80
- DaVita pricing release, Aug 8 2024: https://davita.mediaroom.com/2024-08-08-DaVita-Inc-Announces-Pricing-of-1-0-Billion-Senior-Notes-Offering
- Tenet pricing release, Nov 3 2025: https://investor.tenethealth.com/press-releases/press-release-details/2025/Tenet-Announces-Upsizing-and-Pricing-of-Its-2-25-Billion-Private-Offerings-of-Senior-Secured-Notes-and-Senior-Notes/default.aspx
- Performance Food Group pricing release, Sep 4 2024: https://www.businesswire.com/news/home/20240904107521/en/
- Post Holdings pricing release, Mar 4 2026: https://www.sec.gov/Archives/edgar/data/1530950/000153095026000038/ex99-1pricingprmar26.htm
- Sirius XM Radio 2032 notes, Feb 2026: https://www.lw.com/en/news/2026/02/latham-advises-on-sirius-xm-radio-llc-senior-notes-offering
- Transocean pricing release, Apr 2024: https://www.sec.gov/Archives/edgar/data/1451505/000145150524000039/rig-20240411xex99d1.htm
- Kinetik offering, Jun 2022: https://www.lw.com/en/news/2022/06/latham-advises-the-initial-purchasers-in-kinetik-sustainability-linked-senior-notes-offering
- XPO ratings, Nov 2026 (Fitch BBB-, S&P BB+, Moody's Ba1 on the company): https://www.freightwaves.com/news/one-of-3-ratings-agencies-now-has-xpo-as-investment-grade

Checked on Dec 20, 2026. Bonds are called, ratings move: refresh the sheet each term.
