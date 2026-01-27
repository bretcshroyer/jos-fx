import sqlite3
import pandas as pd
from sqlalchemy import create_engine, text

def create_database(df):
    # Create a connection to a new SQLite database
    engine = create_engine('sqlite:///tickdata.db')

    # Create the table with the correct schema and primary key
    create_table_query = '''
    CREATE TABLE IF NOT EXISTS price_data (
        time TEXT,
        instrument TEXT,
        granularity TEXT,
        volume REAL,
        mid_o TEXT,
        mid_h TEXT,
        mid_l TEXT,
        mid_c TEXT,
        bid_o TEXT,
        bid_h TEXT,
        bid_l TEXT,
        bid_c TEXT,
        ask_o TEXT,
        ask_h TEXT,
        ask_l TEXT,
        ask_c TEXT,
        PRIMARY KEY (time, instrument, granularity)
    )
    '''

    # Execute the create table query
    with engine.connect() as conn:
        conn.execute(text(create_table_query))

    # Insert the data from the DataFrame
    df.to_sql('price_data', engine, if_exists='append', index=False)

    print("Database created and data successfully stored.")

def save_data(df):
    # Create a connection to a new SQLite database
    #engine = create_engine('sqlite:///tickdata.db')
    #df.to_sql('#price_data_temp_table', con=engine, index=False, if_exists='replace')

    conn = sqlite3.connect('tickdata.db')
    cursor = conn.cursor()
    
    # Ensure the table exists with the correct schema
    create_table_query = '''
    CREATE TABLE IF NOT EXISTS price_data (
        time TEXT,
        instrument TEXT,
        granularity TEXT,
        volume REAL,
        mid_o TEXT,
        mid_h TEXT,
        mid_l TEXT,
        mid_c TEXT,
        bid_o TEXT,
        bid_h TEXT,
        bid_l TEXT,
        bid_c TEXT,
        ask_o TEXT,
        ask_h TEXT,
        ask_l TEXT,
        ask_c TEXT,
        PRIMARY KEY (time, instrument, granularity)
    )
    '''
    cursor.execute(create_table_query)

    df.to_sql('temp_table', con=conn, index=False, if_exists='replace')
      
    cursor.execute('''
    INSERT OR IGNORE INTO price_data (time, instrument, granularity, volume, mid_o, mid_h, mid_l, mid_c, bid_o, bid_h, bid_l, bid_c, ask_o, ask_h, ask_l, ask_c)
    SELECT time, instrument, granularity, volume, mid_o, mid_h, mid_l, mid_c, bid_o, bid_h, bid_l, bid_c, ask_o, ask_h, ask_l, ask_c
    FROM temp_table
    ''')

    conn.commit()
    conn.close()