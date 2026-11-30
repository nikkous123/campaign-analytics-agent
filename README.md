# Campaign Analytics Agent

A Google ADK agent for exploring synthetic advertising campaign data. Ask questions in plain English, compare campaign KPIs, and explore trends and forecasts in Streamlit.

## Run locally

Install Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Open a terminal in the repository root and run:

```sh
uv sync
```

Copy `.env.example` to `.env` and set `GOOGLE_API_KEY` to your own [Google AI Studio API key](https://aistudio.google.com/apikey). Keep `.env` local. The repository includes the synthetic SQLite database at `data/campaigns.db`.

```sh
uv run streamlit run app.py
```

For the terminal interface, run `uv run python agent.py` from the repository root.

## Try it

Ask “Which campaign has the most clicks?” The sample data should return **New Year Promo** with **27 clicks**. In the same chat, ask “What’s the conversion rate for that campaign?” The expected result is **29.63%** from 8 conversions and 27 clicks.

The agent uses a read-only SQLite connection. Dedicated metrics tools aggregate ad spend separately from event counts so that an ad’s spend is counted once even when the ad has multiple events.

## Review materials

- [Submission overview and app walkthrough](docs/Campaign_Analytics_Submission_Overview.pdf)
- [27 example questions and expected results](docs/Campaign_Analytics_27_Questions.txt)
- [Database schema](docs/schema.png)
