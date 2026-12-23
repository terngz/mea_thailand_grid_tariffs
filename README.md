# MEA Thailand Grid Tariffs

Custom Component for Home Assistant to parse real-time electricity tariff rates from the Metropolitan Electricity Authority (MEA) official website.

> **Disclaimer:** This is an unofficial, community-developed integration and is not affiliated with or endorsed by the Metropolitan Electricity Authority (MEA).

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/Y8I2292JV2)
---

## Features

* **MEA Type 1 (Residential / Household) Tariffs:**
  * **Rate 1.1:** Household consumption < 150 kWh (Tier 1–5 breakdown)
  * **Rate 1.2:** Household consumption > 150 kWh (Tier 1–3 breakdown)
  * **Rate 1.3.1:** TOU Voltage 12–24 kV (On-Peak / Off-Peak)
  * **Rate 1.3.2:** TOU Voltage < 12 kV (On-Peak / Off-Peak)
* **MEA Type 2 (Small General Service / Business) Tariffs:**
  * **Rate 2.1.1:** Small business 12–24 kV (flat rate)
  * **Rate 2.1.2:** Small business < 12 kV (Tier 1–3 breakdown)
  * **Rate 2.2.1:** TOU 12–24 kV (On-Peak / Off-Peak)
  * **Rate 2.2.2:** TOU < 12 kV (On-Peak / Off-Peak)
* **Automatic Ft Tracking:** Fetches current Ft values with satang-per-unit state attributes.
* **Service Charge Tracking:** Dedicated monthly base service charge entity per tariff selection.
* **Optional Feed-in Unit Price (Electricity Seller):** Optional sensor showing the MEA feed-in purchase price (2.200 THB/kWh) for electricity sellers. Enable it with the checkbox during setup, or later from the integration's Options flow.
* **TOU Status Tracking:** Status and day-type sensors indicating current On-Peak / Off-Peak period (accounting for weekends and MEA public holidays).
* **Local-First Holiday Sync:** The MEA TOU Off-Peak holiday list is fetched from the official MEA website and stored in `holidays.txt`. On subsequent runs the local file is used first, and the website is only queried when the current year is missing or during the December 28–31 rollover window for next year's holidays. Existing holiday dates for years not returned by the website are preserved when the file is updated.
* **Manual Holiday Refresh:** TOU configurations include a **Refresh holidays** button that forces an immediate fetch from the MEA website and rewrites `holidays.txt`, bypassing the automatic schedule and cooldown checks.
* **UI Config Flow:** Easy configuration directly through the Home Assistant interface, with a first step to choose the tariff category (Type 1 Residential or Type 2 Small General Service).

---

## Sensor Entities

The entities generated depend on the sub-tariff category selected during integration setup. All entity IDs use the base prefix `sensor.mea_thailand_grid_tariff_`.

### Overview

| Sensor Category | Entity ID Pattern | Unit | Description |
| :--- | :--- | :---: | :--- |
| **Tier Rate** | `sensor.mea_thailand_grid_tariff_<slug>_tier<N>_<range>` | `THB/kWh` | Step/tiered consumption rate |
| **Ft Rate** | `sensor.mea_thailand_grid_tariff_<slug>_ft_rate` | `THB/kWh` | Global current Ft variable rate |
| **Feed-in Unit Price** | `sensor.mea_thailand_grid_tariff_<slug>_feed_in` | `THB/kWh` | Optional MEA feed-in purchase price for electricity sellers (2.200) |
| **Service Charge** | `sensor.mea_thailand_grid_tariff_<slug>_service_charge` | `THB` | Base monthly service fee |
| **On Peak Rate** | `sensor.mea_thailand_grid_tariff_<slug>_on_peak` | `THB/kWh` | TOU peak electricity rate |
| **Off Peak Rate** | `sensor.mea_thailand_grid_tariff_<slug>_off_peak` | `THB/kWh` | TOU off-peak electricity rate |
| **TOU Status** | `sensor.mea_thailand_grid_tariff_<slug>_tou_time_status` | String | Current TOU period status |
| **TOU Day Type** | `sensor.mea_thailand_grid_tariff_<slug>_tou_day_type` | String | TOU day classification (Holiday / Weekend / Weekday) |

---

### Generated Entities by Selected Sub-Tariff

<details>
<summary><b>Type 1.1 — Household ≤ 150 kWh (le150)</b></summary>

* `sensor.mea_thailand_grid_tariff_type_1_1_below_150_tier1_1_15`
* `sensor.mea_thailand_grid_tariff_type_1_1_below_150_tier2_16_25`
* `sensor.mea_thailand_grid_tariff_type_1_1_below_150_tier3_26_200`
* `sensor.mea_thailand_grid_tariff_type_1_1_below_150_tier4_201_400`
* `sensor.mea_thailand_grid_tariff_type_1_1_below_150_tier5_401_onward`
* `sensor.mea_thailand_grid_tariff_type_1_1_below_150_service_charge`
* `sensor.mea_thailand_grid_tariff_type_1_1_below_150_ft_rate`

</details>

<details>
<summary><b>Type 1.2 — Household > 150 kWh (gt150)</b></summary>

* `sensor.mea_thailand_grid_tariff_type_1_2_greater_150_tier1_1_200`
* `sensor.mea_thailand_grid_tariff_type_1_2_greater_150_tier2_201_400`
* `sensor.mea_thailand_grid_tariff_type_1_2_greater_150_tier3_401_onward`
* `sensor.mea_thailand_grid_tariff_type_1_2_greater_150_service_charge`
* `sensor.mea_thailand_grid_tariff_type_1_2_greater_150_ft_rate`

</details>

<details>
<summary><b>Type 1.3.1 — TOU Voltage 12–24 kV (tou_131)</b></summary>

* `sensor.mea_thailand_grid_tariff_type_1_3_1_tou_12_24_on_peak`
* `sensor.mea_thailand_grid_tariff_type_1_3_1_tou_12_24_off_peak`
* `sensor.mea_thailand_grid_tariff_type_1_3_1_tou_12_24_tou_time_status`
* `sensor.mea_thailand_grid_tariff_type_1_3_1_tou_12_24_tou_day_type`
* `sensor.mea_thailand_grid_tariff_type_1_3_1_tou_12_24_service_charge`
* `sensor.mea_thailand_grid_tariff_type_1_3_1_tou_12_24_ft_rate`

</details>

<details>
<summary><b>Type 1.3.2 — TOU Voltage < 12 kV (tou_132)</b></summary>

* `sensor.mea_thailand_grid_tariff_type_1_3_2_tou_under_12_on_peak`
* `sensor.mea_thailand_grid_tariff_type_1_3_2_tou_under_12_off_peak`
* `sensor.mea_thailand_grid_tariff_type_1_3_2_tou_under_12_tou_time_status`
* `sensor.mea_thailand_grid_tariff_type_1_3_2_tou_under_12_tou_day_type`
* `sensor.mea_thailand_grid_tariff_type_1_3_2_tou_under_12_service_charge`
* `sensor.mea_thailand_grid_tariff_type_1_3_2_tou_under_12_ft_rate`

</details>

<details>
<summary><b>Type 2.1.1 — Small Business 12–24 kV (sb_211)</b></summary>

* `sensor.mea_thailand_grid_tariff_type_2_1_1_12_24_tier1`
* `sensor.mea_thailand_grid_tariff_type_2_1_1_12_24_service_charge`
* `sensor.mea_thailand_grid_tariff_type_2_1_1_12_24_ft_rate`

</details>

<details>
<summary><b>Type 2.1.2 — Small Business < 12 kV (sb_212)</b></summary>

* `sensor.mea_thailand_grid_tariff_type_2_1_2_below_12_tier1_1_150`
* `sensor.mea_thailand_grid_tariff_type_2_1_2_below_12_tier2_151_400`
* `sensor.mea_thailand_grid_tariff_type_2_1_2_below_12_tier3_401_onward`
* `sensor.mea_thailand_grid_tariff_type_2_1_2_below_12_service_charge`
* `sensor.mea_thailand_grid_tariff_type_2_1_2_below_12_ft_rate`

</details>

<details>
<summary><b>Type 2.2.1 — TOU Voltage 12–24 kV (sb_tou_221)</b></summary>

* `sensor.mea_thailand_grid_tariff_type_2_2_1_tou_12_24_on_peak`
* `sensor.mea_thailand_grid_tariff_type_2_2_1_tou_12_24_off_peak`
* `sensor.mea_thailand_grid_tariff_type_2_2_1_tou_12_24_tou_time_status`
* `sensor.mea_thailand_grid_tariff_type_2_2_1_tou_12_24_tou_day_type`
* `sensor.mea_thailand_grid_tariff_type_2_2_1_tou_12_24_service_charge`
* `sensor.mea_thailand_grid_tariff_type_2_2_1_tou_12_24_ft_rate`

</details>

<details>
<summary><b>Type 2.2.2 — TOU Voltage < 12 kV (sb_tou_222)</b></summary>

* `sensor.mea_thailand_grid_tariff_type_2_2_2_tou_below_12_on_peak`
* `sensor.mea_thailand_grid_tariff_type_2_2_2_tou_below_12_off_peak`
* `sensor.mea_thailand_grid_tariff_type_2_2_2_tou_below_12_tou_time_status`
* `sensor.mea_thailand_grid_tariff_type_2_2_2_tou_below_12_tou_day_type`
* `sensor.mea_thailand_grid_tariff_type_2_2_2_tou_below_12_service_charge`
* `sensor.mea_thailand_grid_tariff_type_2_2_2_tou_below_12_ft_rate`

</details>

---

## Button Entities

Button entities are created per config entry. All entity IDs use the base prefix `button.mea_thailand_grid_tariff_`.

| Button | Entity ID Pattern | Available For | Description |
| :--- | :--- | :--- | :--- |
| **Refresh Tariffs** | `button.mea_thailand_grid_tariff_<slug>_refresh` | All tariffs | Re-fetches tariff rates and Ft from the MEA website |
| **Refresh Holidays** | `button.mea_thailand_grid_tariff_<slug>_refresh_holidays` | TOU tariffs only (1.3.1, 1.3.2, 2.2.1, 2.2.2) | Forces a fresh fetch of the TOU holiday list and rewrites `holidays.txt` |

---

## TOU Off-Peak Holidays

TOU tariffs treat MEA public holidays as Off-Peak days for the entire day. The integration keeps the MEA TOU Off-Peak holiday list in `holidays.txt` (one `YYYY-MM-DD` date per line, inside the integration directory).

### How the holiday list is kept up to date

* **Local-first loading:** On startup and on normal refreshes, the integration reads the local `holidays.txt` first instead of fetching the MEA website. The website is only fetched when the local file does not yet contain the current year's holidays.
* **Automatic yearly rollover check:** During the December 28–31 window, the integration checks whether next year's holidays are already present. If not, it fetches the updated list from the MEA website once per day (with a 24-hour cooldown between attempts) and writes it to `holidays.txt`. Dates belonging to years not returned by the website are preserved, so the current year's holidays (including December 31) are kept when the website only publishes next year's list.
* **Manual force refresh:** For TOU configurations, the **Refresh holidays** button performs an immediate fetch from the MEA website and rewrites `holidays.txt`, bypassing the yearly window and cooldown checks.
* **Offline fallback:** If the MEA website is unavailable, the integration keeps using the last known holidays from memory or `holidays.txt`; the TOU status sensors continue to work with weekend and time-of-day rules.

The **TOU Day Type** sensor exposes the current holiday metadata as state attributes:

* `holiday_source` — `mea_web` when freshly fetched, or `file` when loaded from `holidays.txt`
* `holiday_years` — list of years covered by the loaded holidays
* `holidays_count` — number of holiday dates loaded
* `holidays_updated_at` — timestamp of the last successful fetch (when available)
* `holiday_name` — holiday name for today, when provided by the MEA website (live fetch only)

> The holiday list only affects which days are treated as Off-Peak for TOU tariffs. Weekend rules, the daily On-Peak window (09:00–22:00 on weekdays), and all tariff/Ft rates are unchanged.

---

## Installation

### Method 1: HACS (Custom Repository)
1. Open **HACS** in Home Assistant.
2. Click the three dots in the top-right corner and select **Custom repositories**.
3. Add Repository URL: `https://github.com/terngz/mea_thailand_grid_tariffs`
4. Select **Integration** as the category and click **Add**.
5. Find **MEA Thailand Grid Tariffs** and click **Download**.
6. Restart Home Assistant.

### Method 2: Manual Installation
1. Download the latest release from the Releases page.
2. Copy the `custom_components/mea_thailand_grid_tariffs` directory to your Home Assistant `/config/custom_components/` directory.
3. Restart Home Assistant.

---

## Configuration

1. Navigate to **Settings** -> **Devices & Services**.
2. Click **Add Integration**.
3. Search for `MEA Thailand Grid Tariffs`.
4. Choose the **tariff category**:
   * **Residential (Type 1)** — household tariffs
   * **Small General Service (Type 2)** — small business tariffs
5. Then select the specific rate you want to track (e.g. Type 1.1 < 150 Units, Type 2.1.2 < 12 kV, Type 2.2.1 TOU, etc.). Electricity sellers can also tick **For electricity sellers: add MEA Thailand Grid Tariff Feed-in Unit price (2.200 THB/kWh)** to add the optional Feed-in sensor.
6. Click **Submit**.
7. Existing entries can enable or disable the Feed-in sensor later from the integration's **Configure** (Options flow).

---

## Development & Credits

* Developed by [@terngz](https://github.com/terngz)
* Data Source: [Metropolitan Electricity Authority (MEA)](https://www.mea.or.th/)

---

## Acknowledgements & Inspiration

* **Development Approach:** No legacy code from the original repository was used. The codebase was completely rewritten from the ground up using **AI Vibe Coding** (assisted by Claude & Gemini) to fit a new architecture, custom entity structure, and personal preferences.
