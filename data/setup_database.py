"""
Run this script once to create and populate the SQLite database.

Usage:
    python setup_database.py
"""

import sqlite3
import random
from datetime import datetime, timedelta

DB_PATH = "campaigns.db"


def create_tables(conn):
    """Create the database schema."""
    cursor = conn.cursor()

    cursor.executescript("""
        -- Campaigns table
        CREATE TABLE IF NOT EXISTS campaigns (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            budget REAL NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            status TEXT NOT NULL
        );

        -- Ads table
        CREATE TABLE IF NOT EXISTS ads (
            id INTEGER PRIMARY KEY,
            campaign_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            format TEXT NOT NULL,
            spend REAL NOT NULL,
            FOREIGN KEY (campaign_id) REFERENCES campaigns(id)
        );

        -- Events table (views, clicks, conversions)
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY,
            ad_id INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            user_age INTEGER,
            user_location TEXT,
            timestamp TEXT NOT NULL,
            FOREIGN KEY (ad_id) REFERENCES ads(id)
        );
    """)
    conn.commit()


def seed_data(conn):
    """Insert sample data into the database."""
    cursor = conn.cursor()

    # Sample campaigns
    campaigns = [
        ("Summer Sale", 5000.00, "2025-06-01", "2025-08-31", "completed"),
        ("Back to School", 3000.00, "2025-08-15", "2025-09-15", "completed"),
        ("Holiday Special", 8000.00, "2025-11-01", "2025-12-31", "active"),
        ("New Year Promo", 4000.00, "2026-01-01", "2026-01-31", "active"),
        ("Spring Collection", 2500.00, "2025-03-01", "2025-05-31", "completed"),
    ]

    cursor.executemany(
        "INSERT INTO campaigns (name, budget, start_date, end_date, status) VALUES (?, ?, ?, ?, ?)",
        campaigns
    )

    # Sample ads for each campaign
    ad_formats = ["banner", "video", "carousel", "story"]
    ad_id = 1
    ads_data = []

    for campaign_id in range(1, 6):
        num_ads = random.randint(2, 4)
        for i in range(num_ads):
            title = f"Ad {ad_id}"
            format_type = random.choice(ad_formats)
            spend = round(random.uniform(100, 1000), 2)
            ads_data.append((campaign_id, title, format_type, spend))
            ad_id += 1

    cursor.executemany(
        "INSERT INTO ads (campaign_id, title, format, spend) VALUES (?, ?, ?, ?)",
        ads_data
    )

    # Get total number of ads
    total_ads = len(ads_data)

    # Sample events
    locations = ["New York", "Los Angeles", "Chicago", "Houston", "Phoenix", "Philadelphia"]
    event_types = ["view", "click", "conversion"]
    events_data = []

    base_date = datetime(2025, 6, 1)

    for _ in range(500):  # 500 events total
        ad_id = random.randint(1, total_ads)
        # Weight towards views, fewer clicks, even fewer conversions
        event_type = random.choices(event_types, weights=[70, 25, 5])[0]
        user_age = random.randint(18, 65)
        user_location = random.choice(locations)
        days_offset = random.randint(0, 200)
        timestamp = (base_date + timedelta(days=days_offset)).isoformat()

        events_data.append((ad_id, event_type, user_age, user_location, timestamp))

    cursor.executemany(
        "INSERT INTO events (ad_id, event_type, user_age, user_location, timestamp) VALUES (?, ?, ?, ?, ?)",
        events_data
    )

    conn.commit()


def main():
    """Set up the database."""
    conn = sqlite3.connect(DB_PATH)

    print("Creating tables...")
    create_tables(conn)

    print("Seeding data...")
    seed_data(conn)

    # Print summary
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM campaigns")
    print(f"  - {cursor.fetchone()[0]} campaigns")

    cursor.execute("SELECT COUNT(*) FROM ads")
    print(f"  - {cursor.fetchone()[0]} ads")

    cursor.execute("SELECT COUNT(*) FROM events")
    print(f"  - {cursor.fetchone()[0]} events")

    conn.close()
    print(f"\nDatabase created: {DB_PATH}")


if __name__ == "__main__":
    main()
