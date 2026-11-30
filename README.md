# Campaign Analytics Agent

Ask questions about advertising campaigns in plain English, compare campaign performance, and explore trends and forecasts in Streamlit. The project uses Google ADK, Gemini, and a bundled SQLite database with synthetic advertising data.

## What you can do

| Workspace | What it shows |
| --- | --- |
| Agent chat | Ask about clicks, conversions, spend, and campaign performance. Follow up in the same chat to refer to a previous result. |
| Campaign analyses | Explore performance by ad format, age group, or location, and ask for recommendations based on the results. |
| Campaign metrics and comparison | Review spend, views, clicks, conversions, conversion rate, and cost per conversion across campaigns. |
| Trends and forecasting | Plot daily or weekly views, clicks, or conversions and compare forecasting methods when there is enough history. |

## Database schema

The database has three tables. Each campaign can have multiple ads, and each ad can have multiple events.

![Entity-relationship diagram showing primary keys, foreign keys, and column types](docs/full-schema.png)

<details>
<summary>View the campaigns, ads, and events snapshot</summary>

![Campaigns, ads, and events data snapshot](docs/Campaigns%20_%20Ads%20_%20Events.png)

</details>

## Streamlit interface

![Streamlit workspace with a chat input and four campaign analytics tools](docs/screenshots/workspace.png)

<details>
<summary>Suggested questions</summary>

Pick a starter prompt or enter your own question in the chat.

![Suggested questions in the Streamlit app](docs/screenshots/suggested-questions.png)

</details>

<details>
<summary>Campaign comparison</summary>

The chart shows conversion counts for all five campaigns. The dashed marker is the average of 5.2 conversions per campaign.

![Campaign comparison in the Streamlit app](docs/screenshots/campaign-comparison.png)

</details>

<details>
<summary>Time series and forecasting</summary>

Weekly views across all campaigns, with a moving average, a linear trend, and a dashed damped-trend forecast.

![Time series and forecasting in the Streamlit app](docs/screenshots/forecast.png)

</details>

<details>
<summary>Campaign analyses</summary>

Choose a campaign and an analysis topic such as budget efficiency, ad format, audience age, location, or conversion performance.

![Campaign analyses in the Streamlit app](docs/screenshots/campaign-analysis.png)

</details>

## Run locally

Install Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Open a terminal in the repository root and install the locked dependencies.

```sh
uv sync --locked
```

Copy `.env.example` to `.env` and replace the placeholder with your own [Google AI Studio API key](https://aistudio.google.com/apikey). Keep `.env` local. The bundled database at `data/campaigns.db` is ready to use.

Launch the Streamlit app from the repository root.

```sh
uv run streamlit run app.py
```

For the terminal interface, run `uv run python agent.py` from the same directory.

## Streamlit example

The main workspace has a chat input and four tool buttons. Open **Campaign comparison** to compare campaigns directly from the SQLite data.

1. Select **Summer Sale** and **Back to School**.
2. Set **Metric to chart** to **Conversion rate**.
3. Use the table to check the counts behind each rate.

| Metric | Summer Sale | Back to School |
| --- | ---: | ---: |
| Clicks | 25 | 23 |
| Conversions | 4 | 5 |
| Conversion rate | 16.00% | 21.74% |
| Cost per conversion | $469.19 | $291.77 |

![Streamlit comparison of Summer Sale and Back to School](docs/screenshots/two-campaign-comparison.png)

*The screenshot shows the Conversions chart. Select **Conversion rate** to see the percentage comparison and its all-campaign reference.*

Back to School recorded one more conversion on two fewer clicks. The chart also shows the **22.22%** all-campaign reference, calculated from **26 conversions and 117 clicks**.

## Try a conversation

1. Ask **“Which campaign has the most clicks?”** The expected answer is **New Year Promo**, with **27 clicks**.
2. In the same chat, ask **“What’s the conversion rate for that campaign?”** The expected answer is **29.63%**, based on **8 conversions and 27 clicks**.

## How the agent calculates metrics

The agent queries SQLite through a read-only connection and uses dedicated tools for recurring calculations. Campaign spend is stored at the ad level, while clicks and conversions are recorded as events. The metrics tools aggregate ad spend and event counts separately before combining them, so an ad with several events contributes its spend only once.

Conversion rate is conversions divided by clicks. Cost per conversion is spend divided by conversions. The database can count conversions in a specific month, but it stores spend per ad without a monthly breakdown, so monthly cost per conversion cannot be calculated from this dataset.

## Testing and review materials

The submission includes 27 example prompts with expected results and edge cases, including follow-up questions and requests that exceed the available data.

- [Submission overview and Streamlit walkthrough](docs/Campaign_Analytics_Submission_Overview.pdf)
- [27 example questions and answer checks](docs/Campaign_Analytics_27_Questions.txt)
- [Synthetic database generator](data/setup_database.py)
