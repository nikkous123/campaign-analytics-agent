# Campaign Analytics Agent

**Author:** Nikolas Kousoulis

Ask questions about advertising campaigns in plain English, compare campaign performance, and explore trends and forecasts in Streamlit. The project uses Google ADK, Gemini, and a bundled SQLite database with synthetic advertising data.

**[Watch the Streamlit demos](#streamlit-interface)** · [Run locally](#run-locally)

## What you can do

| Workspace | What it shows |
| --- | --- |
| Agent chat | Ask about clicks, conversions, spend, and campaign performance. Follow up in the same chat to refer to a previous result. |
| Campaign analyses | Explore performance by ad format, age group, or location, and ask for recommendations based on the results. |
| Campaign metrics and comparison | Review spend, views, clicks, conversions, conversion rate, and cost per conversion across campaigns. |
| Trends and forecasting | Plot daily or weekly views, clicks, or conversions and compare forecasting methods when there is enough history. |

## Database

The app reads from a bundled SQLite database with synthetic advertising data. The `campaigns` table stores campaign names, budgets, dates, and status. Each campaign can have multiple ads in `ads`, which records each ad’s format and spend. The `events` table links views, clicks, and conversions to the ad that generated them, with a timestamp and audience age or location when available.

For example, the app can follow the links from Summer Sale to its ads and count 25 clicks and 4 conversions, giving a conversion rate of 16%. To calculate campaign spend, it sums each ad’s spend once, regardless of how many events the ad generated.

### Schema

![Entity-relationship diagram showing primary keys, foreign keys, and column types](docs/full-schema.png)

<details>
<summary>View the campaigns, ads, and events snapshot</summary>

![Campaigns, ads, and events data snapshot](docs/Campaigns%20_%20Ads%20_%20Events.png)

</details>

## Streamlit interface

### Campaign comparison (Click '▶' to see a demo)

Start with two campaigns, then use **+** to compare up to five. Switch chart metrics to compare budget, total spend, views, clicks, conversions, conversion rate, and cost per conversion.

![Campaign comparison demo](docs/demos/campaign-comparison.gif)

---

### Get campaign recommendations (Click '▶' to see a demo)

Open **Campaign analyses**, select **All campaigns → Conversion performance**, then click **Ask for recommendations** to see what the agent suggests investigating based on the recorded campaign data.

![Campaign recommendations demo](docs/demos/campaign-recommendations.gif)

---

### Ask a question and explore follow-ups (Click '▶' to see a demo)

Type a question in the chat, then select a suggested follow-up under **Continue exploring**.

![Campaign analytics chat and suggested follow-up demo](docs/demos/chat-follow-ups.gif)

### Tool demos

Expand a panel below to watch the other demos.

<details>
<summary>Time series and forecasting</summary>

Switch Summer Sale’s weekly chart from views to clicks, then explore model fits and forecasts for all campaigns.
(Click '▶' to see a demo)

![Time series and forecasting demo](docs/demos/time-series.gif)

</details>

<details>
<summary>Campaign analyses</summary>

Browse suggested questions, ask for a location-level test for Summer Sale, then run an analysis of its ad formats.
(Click '▶' to see a demo)

![Campaign analyses demo](docs/demos/campaign-analysis.gif)

</details>

<details>
<summary>Metrics Statistics</summary>

Open the metrics panel to review campaign KPIs.
(Click '▶' to see a demo)

![Metrics Statistics demo](docs/demos/metrics-statistics.gif)

</details>

## Run locally

On GitHub, select **Code → Download ZIP**, extract the archive, and open the folder containing `app.py` and `pyproject.toml` in VS Code or a terminal.

Install Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Open a terminal in the repository root and install the locked dependencies.

```sh
uv sync --locked
```

### Set up your Gemini API key

1. Open [Google AI Studio → API keys](https://aistudio.google.com/apikey) and sign in. Copy an existing key from your project or select **Create API key**.
2. In the repository root, copy `.env.example` to a new file named `.env` if you haven't created it yet.

   **Windows PowerShell**

   ```powershell
   Copy-Item .env.example .env
   ```

   **macOS or Linux**

   ```sh
   cp .env.example .env
   ```

3. Open `.env` in your editor. Replace `your_api_key_here` with your own key, keeping the variable name as shown below. Save the file and keep it local.

   ```dotenv
   GOOGLE_API_KEY=your_api_key_here
   ```

The key enables live chat, suggested follow-ups, and recommendations. Campaign comparison, Metrics Statistics, and Time series can run without a key using the bundled database at `data/campaigns.db`.

### Launch the app

Launch the Streamlit app from the repository root.

```sh
uv run streamlit run app.py
```

(To run the original CLI-only version, open the VS Code terminal in the repository root and run `uv run python agent.py`.)

## How the agent calculates metrics

The agent queries SQLite through a read-only connection and uses dedicated tools for recurring calculations. Campaign spend is stored at the ad level, while clicks and conversions are recorded as events. The metrics tools aggregate ad spend and event counts separately before combining them, so an ad with several events contributes its spend only once.

Conversion rate is conversions divided by clicks. Cost per conversion is spend divided by conversions. The database can count conversions in a specific month, but it stores spend per ad without a monthly breakdown, so monthly cost per conversion cannot be calculated from this dataset.

## Agent instructions and tools

The Google ADK instructions guide the agent on which tool to call, how to calculate metrics, and what to say when the database cannot answer a question.

| Instruction | Why it was added |
| --- | --- |
| Match the query to the data and the requested scope. Ask for the year if a date range is ambiguous. | Event timestamps support date-based counts. Spend is stored per ad, so it cannot be allocated by event date, age, or location. Revenue and conversion value are also unavailable, which rules out profitability comparisons. |
| Use the documented joins and count event types from a single aggregation. Keep ads with no events in per-ad results. | Joining raw event rows can multiply spend or counts. Keeping ads with zero activity makes the breakdown complete. |
| Show the counts behind conversion rates. Use the same filters for clicks and conversions, and report a rate as undefined when clicks are zero. | Readers can verify the percentage and see when it rests on only a few events. |
| Verify claims against tool results, report ties, and check unknown campaign names. | An empty result can mean a missing campaign or a valid campaign with no matching activity. |
| Explain comparisons in plain English and give a next step grounded in the results. Treat possible causes as hypotheses and flag small samples. | A difference in observed performance can suggest what to test. Changing budget or targeting requires more evidence. |

### Registered tools

| Tool | Why it was added |
| --- | --- |
| `list_campaigns` | Returns the available campaigns and their names so the agent can answer discovery questions and resolve references such as “the first two campaigns.” |
| `get_schema` | Gives the agent the actual SQLite schema so it can check table names, columns, and join keys before composing a query. |
| `query_database` | Lets the agent answer flexible questions with read-only SQLite queries, such as event counts by location or date. |
| `get_campaign_metrics` | Provides consistent campaign-level spend, event counts, and efficiency metrics. Spend and events are aggregated separately so each ad’s spend is counted once. |
| `compare_campaigns` | Reuses the campaign metrics logic for two named campaigns, returning figures suitable for a side-by-side comparison and identifying missing campaign names. |
| `get_ad_format_metrics` | Calculates spend and event counts by campaign and ad format. It counts events per ad before combining them with spend so format-level cost per conversion stays accurate. |
| `get_recommendations` | Turns observed counts and efficiency metrics into next steps. It can screen for low click counts or compare age bands, and suggests collecting more data when the evidence is limited. |

The `check_period_spend` callback runs before the agent plans a query. It catches recognizable date-filtered spend or cost-per-conversion requests, including supported follow-ups, and offers date-filtered event counts or all-time cost metrics instead.

See the implementation in [agent.py](agent.py).

## Try the app yourself

Start a new chat and try these two questions in order.

1. Ask **“Which campaign has the most clicks?”** The expected answer is **New Year Promo**, with **27 clicks**.
2. In the same chat, ask **“What’s the conversion rate for that campaign?”** The expected answer is **29.63%**, based on **8 conversions and 27 clicks**.

## Testing and review materials

The submission includes 27 example prompts with expected results and edge cases, including follow-up questions and requests that exceed the available data.

- [Submission overview and Streamlit walkthrough](docs/Campaign_Analytics_Submission_Overview.pdf)
- [27 example questions and answer checks](docs/Campaign_Analytics_27_Questions.txt)
- [Synthetic database generator](data/setup_database.py)
