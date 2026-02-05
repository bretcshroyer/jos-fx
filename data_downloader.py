import pandas as pd
import oandapyV20
import oandapyV20.endpoints.instruments as instruments
import configparser
from database_functions import save_data
from datetime import datetime, timedelta, timezone
import time

def fetch_candles(client, instrument, granularity, from_time, to_time=None, count=5000):
    params = {
        "granularity": granularity,
        "from": from_time,
        "count": count,
        "price": "MBA" # Fetch Mid, Bid, and Ask
    }
    if to_time:
        params["to"] = to_time
    
    r = instruments.InstrumentsCandles(instrument, params=params)
    client.request(r)
    
    candles = []
    for candle in r.response['candles']:
        if candle['complete']:
            row = {
                'time': candle['time'],
                'instrument': instrument,
                'granularity': granularity,
                'volume': candle['volume']
            }
            # Mid prices
            row['mid_o'] = candle['mid']['o']
            row['mid_h'] = candle['mid']['h']
            row['mid_l'] = candle['mid']['l']
            row['mid_c'] = candle['mid']['c']
            # Bid prices
            row['bid_o'] = candle['bid']['o']
            row['bid_h'] = candle['bid']['h']
            row['bid_l'] = candle['bid']['l']
            row['bid_c'] = candle['bid']['c']
            # Ask prices
            row['ask_o'] = candle['ask']['o']
            row['ask_h'] = candle['ask']['h']
            row['ask_l'] = candle['ask']['l']
            row['ask_c'] = candle['ask']['c']
            
            candles.append(row)
    
    return pd.DataFrame(candles)

def download_range(client, instrument, granularity, start_date, end_date):
    current_start = start_date
    all_data = []
    
    print(f"Starting download for {instrument} {granularity} from {start_date} to {end_date}")
    
    while current_start < end_date:
        from_time = current_start.strftime('%Y-%m-%dT%H:%M:%SZ')
        print(f"Fetching chunk starting at {from_time}...")
        
        try:
            df = fetch_candles(client, instrument, granularity, from_time)
        except Exception as e:
            print(f"Error fetching candles: {e}")
            break
        
        if df.empty:
            print("No more data found.")
            break
            
        save_data(df)
        all_data.append(df)
        
        # Get the time of the last candle to move the window forward
        last_time_str = df['time'].iloc[-1]
        # OANDA returns "2025-01-01T00:00:00.000000000Z"
        last_time = datetime.fromisoformat(last_time_str.replace('Z', '+00:00'))
        
        # Move start forward by 1 minute to avoid overlap
        current_start = last_time + timedelta(minutes=1)
        
        # Sleep slightly to respect API rate limits
        time.sleep(0.2)
        
    print("Download complete.")

if __name__ == "__main__":
    config = configparser.ConfigParser()
    config.read('../config/config_v20.ini')
    accountID = config['oanda-demo']['account_id']
    access_token = config['oanda-demo']['api_key']
    client = oandapyV20.API(access_token=access_token)
    
    instrument_list = ["USD_JPY", "EUR_JPY"]
    granularity = "M1"
    start_date = datetime(2025, 1, 1, tzinfo=timezone.utc)
    end_date = datetime(2026, 1, 1, tzinfo=timezone.utc)
    
    for instrument in instrument_list:
        download_range(client, instrument, granularity, start_date, end_date)
