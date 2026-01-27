import pandas as pd
import pandas_ta as ta
import sqlite3
from datetime import datetime
import numpy as np
import json

def load_data_from_db(db_path, instrument, granularity):
    conn = sqlite3.connect(db_path)
    query = f"SELECT * FROM price_data WHERE instrument='{instrument}' AND granularity='{granularity}' ORDER BY time"
    df = pd.read_sql_query(query, conn)
    conn.close()
    
    df['time'] = pd.to_datetime(df['time'])
    df.set_index('time', inplace=True)
    
    # Convert price columns to numeric
    price_cols = ['mid_o', 'mid_h', 'mid_l', 'mid_c', 'bid_o', 'bid_h', 'bid_l', 'bid_c', 'ask_o', 'ask_h', 'ask_l', 'ask_c']
    for col in price_cols:
        df[col] = pd.to_numeric(df[col])
        
    return df

def resample_data(df_1m, timeframe='5min'):
    # Resample 1m data to 5m
    resampled = df_1m['mid_c'].resample(timeframe).ohlc()
    resampled.columns = ['open', 'high', 'low', 'close']
    
    # Also get volume
    resampled['volume'] = df_1m['volume'].resample(timeframe).sum()
    
    return resampled

def run_backtest(df_1m, params, initial_balance=10000):
    # 1. Resample to 5m for signal generation
    df_5m = resample_data(df_1m, '5min')
    
    # 2. Calculate MACD using parameters
    macd = df_5m.ta.macd(fast=params['macd_fast'], slow=params['macd_slow'], signal=params['macd_signal'])
    if macd is None:
        print("Error: MACD calculation failed.")
        return pd.DataFrame()
        
    df_5m = pd.concat([df_5m, macd], axis=1)
    
    # Find MACD and signal columns dynamically
    macd_col = [col for col in macd.columns if col.startswith('MACD_')][0]
    signal_col = [col for col in macd.columns if col.startswith('MACDs_')][0]
    print(f"Using MACD col: {macd_col}, Signal col: {signal_col}")
    
    balance = initial_balance
    trades = []
    
    # Track the current index in df_1m to avoid re-searching
    m1_idx = 0
    m1_times = df_1m.index
    
    for i in range(1, len(df_5m)):
        current_time = df_5m.index[i]
        
        # Ensure we are at the right spot in df_1m
        while m1_idx < len(df_1m) and m1_times[m1_idx] < current_time:
            m1_idx += 1
            
        if m1_idx >= len(df_1m):
            break

        # Check for cross
        macd_prev = df_5m[macd_col].iloc[i-1]
        macd_curr = df_5m[macd_col].iloc[i]
        sig_prev = df_5m[signal_col].iloc[i-1]
        sig_curr = df_5m[signal_col].iloc[i]
        
        if pd.isna(macd_prev) or pd.isna(macd_curr) or pd.isna(sig_prev) or pd.isna(sig_curr):
            continue

        long_signal = macd_prev <= sig_prev and macd_curr > sig_curr
        short_signal = macd_prev >= sig_prev and macd_curr < sig_curr

        if long_signal or short_signal:
            m1_row = df_1m.iloc[m1_idx]
            bid = m1_row['bid_c']
            ask = m1_row['ask_c']
            spread = ask - bid
            
            if spread <= 0:
                continue
            
            # Check max spread filter (convert spread to pips)
            spread_pips = spread * 10000
            if spread_pips > params.get('max_spread', 999):
                continue
                
            tp_dist = params['tp_dist_mult'] * spread
            sl_dist = params['sl_dist_mult'] * spread
            target_profit_amount = balance * params['target_profit_pct']
            units = target_profit_amount / tp_dist
            
            if long_signal:
                entry_price = ask
                tp_price = entry_price + tp_dist
                sl_price = entry_price - sl_dist
                pos_type = 'long'
            else:
                entry_price = bid
                tp_price = entry_price - tp_dist
                sl_price = entry_price + sl_dist
                pos_type = 'short'
                
            entry_time = current_time
            
            trade_closed = False
            for j in range(m1_idx, len(df_1m)):
                row_j = df_1m.iloc[j]
                t_j = m1_times[j]
                
                if pos_type == 'long':
                    if row_j['bid_l'] <= sl_price:
                        pnl = (sl_price - entry_price) * units
                        trade_closed = True
                        reason = 'SL'
                    elif row_j['bid_h'] >= tp_price:
                        pnl = (tp_price - entry_price) * units
                        trade_closed = True
                        reason = 'TP'
                else: # short
                    if row_j['ask_h'] >= sl_price:
                        pnl = (entry_price - sl_price) * units
                        trade_closed = True
                        reason = 'SL'
                    elif row_j['ask_l'] <= tp_price:
                        pnl = (entry_price - tp_price) * units
                        trade_closed = True
                        reason = 'TP'
                
                if trade_closed:
                    balance += pnl
                    trades.append({
                        'entry': entry_time, 
                        'exit': t_j, 
                        'type': pos_type, 
                        'pnl': pnl, 
                        'balance': balance, 
                        'reason': reason,
                        'spread_pips': spread * 10000,
                        'entry_price': entry_price,
                        'exit_price': sl_price if reason == 'SL' else tp_price
                    })
                    m1_idx = j + 1
                    break
            
            if not trade_closed:
                break
                
    return pd.DataFrame(trades)

if __name__ == "__main__":
    db_path = "tickdata.db"
    instrument = "EUR_USD"
    granularity = "M1"
    
    # Load parameters
    try:
        with open('strategy_params.json', 'r') as f:
            params = json.load(f)
    except FileNotFoundError:
        print("strategy_params.json not found, using defaults.")
        params = {
            "tp_dist_mult": 2.0,
            "sl_dist_mult": 3.0,
            "target_profit_pct": 0.0025,
            "macd_fast": 12,
            "macd_slow": 26,
            "macd_signal": 9
        }
        
    print(f"Using parameters: {params}")
    
    print("Loading data...")
    df_1m = load_data_from_db(db_path, instrument, granularity)
    print(f"Loaded {len(df_1m)} 1-minute candles.")
    
    if len(df_1m) < 100:
        print("Not enough data to run backtest.")
    else:
        print("Running backtest...")
        results = run_backtest(df_1m, params)
        print(results)
        if not results.empty:
            print(f"\nTotal Net Profit: {results['pnl'].sum():.2f}")
            print(f"Win Rate: {(results['reason'] == 'TP').mean() * 100:.2f}%")
            print(f"Total Trades: {len(results)}")
            
            # Save results to CSV
            results.to_csv('backtest_results.csv', index=False)
            print("\nResults saved to backtest_results.csv")
