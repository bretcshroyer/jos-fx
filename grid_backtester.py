import pandas as pd
import sqlite3
import logging
from grid_manager import GridManager

# Configure logging for backtest
logging.basicConfig(level=logging.INFO, format='%(message)s')

def load_pair_data(db_path, instrument):
    conn = sqlite3.connect(db_path)
    query = f"SELECT time, mid_c, bid_l, bid_h, ask_l, ask_h, bid_c, ask_c FROM price_data WHERE instrument='{instrument}' AND granularity='M1' ORDER BY time"
    df = pd.read_sql_query(query, conn)
    conn.close()
    
    df['time'] = pd.to_datetime(df['time'])
    df.set_index('time', inplace=True)
    
    # Prefix columns to avoid collision during merge
    cols = ['mid_c', 'bid_l', 'bid_h', 'ask_l', 'ask_h', 'bid_c', 'ask_c']
    for col in cols:
        df[col] = pd.to_numeric(df[col], errors='coerce')
        
    df = df[cols].rename(columns={c: f"{instrument}_{c}" for c in cols})
    
    return df

class GridBacktester:
    def __init__(self, initial_balance=10000):
        self.balance = initial_balance
        self.equity = initial_balance
        self.trades = []
        self.open_trades = []
        self.grids = {} # instrument -> GridManager
        
    def add_grid(self, instrument, base_price, rung_spacing_pips, max_open_trades=2000, direction='LONG'):
        self.grids[instrument] = GridManager(instrument, base_price, rung_spacing_pips, max_open_trades, direction)

    def run(self, df_merged):
        print(f"Starting simulation on {len(df_merged)} minutes of data...")
        
        instruments = list(self.grids.keys())
        prev_row = None
        
        # Unique trade ID counter
        trade_id_counter = 0

        for timestamp, row in df_merged.iterrows():
            if prev_row is None:
                prev_row = row
                continue

            # 1. Update existing trades (Check TP)
            closed_this_minute = []
            unrealized_pl = 0
            
            # We need USD_JPY for conversion if the pair is a JPY pair
            usd_jpy_rate = row.get("USD_JPY_bid_c", 150.0)
            
            for trade in self.open_trades:
                inst = trade['instrument']
                direction = trade['type']
                
                # Check for TP
                if direction == 'LONG':
                    curr_bid_h = row[f"{inst}_bid_h"]
                    curr_bid_c = row[f"{inst}_bid_c"]
                    hit_tp = curr_bid_h >= trade['tp_price']
                    pnl_quote = (trade['tp_price'] - trade['entry_price']) * trade['units'] if hit_tp else (curr_bid_c - trade['entry_price']) * trade['units']
                else: # SHORT
                    curr_ask_l = row[f"{inst}_ask_l"]
                    curr_ask_c = row[f"{inst}_ask_c"]
                    hit_tp = curr_ask_l <= trade['tp_price']
                    pnl_quote = (trade['entry_price'] - trade['tp_price']) * trade['units'] if hit_tp else (trade['entry_price'] - curr_ask_c) * trade['units']

                if hit_tp:
                    pnl = pnl_quote / usd_jpy_rate if "JPY" in inst else pnl_quote
                    self.balance += pnl
                    trade.update({
                        'exit_time': timestamp,
                        'exit_price': trade['tp_price'],
                        'pnl': pnl,
                        'reason': 'TP'
                    })
                    self.trades.append(trade)
                    closed_this_minute.append(trade)
                    self.grids[inst].release_rung(trade['id'])
                    #print(f"Trade {trade['id']} closed at {timestamp} for {pnl:.2f} {inst}")
                else:
                    unrealized_pl += pnl_quote / usd_jpy_rate if "JPY" in inst else pnl_quote

            # Remove closed trades
            self.open_trades = [t for t in self.open_trades if t not in closed_this_minute]

            # 2. Check for new entries
            for inst, grid in self.grids.items():
                curr_mid = row[f"{inst}_mid_c"]
                prev_mid = prev_row[f"{inst}_mid_c"]
                
                signal = grid.check_signals(curr_mid, prev_mid)
                if signal:
                    if grid.is_rung_available(signal['index']):
                        if len(grid.active_rungs) < grid.max_open_trades:
                            # Entry!
                            pip_val = 0.01 if "JPY" in inst else 0.0001
                            
                            if grid.direction == 'LONG':
                                entry_price = row[f"{inst}_ask_c"] # Buy at Ask
                                tp_price = entry_price + (7 * pip_val)
                            else: # SHORT
                                entry_price = row[f"{inst}_bid_c"] # Sell at Bid
                                tp_price = entry_price - (7 * pip_val)
                                
                            # Unique units logic
                            base_units = 1000
                            active_units = [t['units'] for t in self.open_trades if t['instrument'] == inst]
                            units = base_units
                            while units in active_units:
                                units += 1
                                
                            trade_id_counter += 1
                            new_trade = {
                                'id': trade_id_counter,
                                'instrument': inst,
                                'type': grid.direction,
                                'entry_time': timestamp,
                                'entry_price': entry_price,
                                'tp_price': tp_price,
                                'units': units,
                                'rung_index': signal['index']
                            }
                            self.open_trades.append(new_trade)
                            grid.occupy_rung(signal['index'], trade_id_counter)

            self.equity = self.balance + unrealized_pl
            prev_row = row

        return pd.DataFrame(self.trades)

if __name__ == "__main__":
    db_path = "tickdata.db"
    
    print("Loading data for all pairs...")
    df_eurusd = load_pair_data(db_path, "EUR_USD")
    df_usdjpy = load_pair_data(db_path, "USD_JPY")
    df_eurjpy = load_pair_data(db_path, "EUR_JPY")
    
    print("Merging dataframes...")
    df_merged = df_eurusd.join([df_usdjpy, df_eurjpy], how='inner')
    print(f"Merged data contains {len(df_merged)} concurrent minutes.")
    
    backtester = GridBacktester()
    # User's reversed directions: Short EUR/USD, Long EUR/JPY, Short USD/JPY
    
    #backtester.add_grid("EUR_USD", base_price=1.2000, rung_spacing_pips=5, direction='SHORT')
    #backtester.add_grid("EUR_JPY", base_price=150.00, rung_spacing_pips=5, direction='LONG')
    #backtester.add_grid("USD_JPY", base_price=160.00, rung_spacing_pips=5, direction='SHORT')
    
    backtester.add_grid("EUR_USD", base_price=1.0000, rung_spacing_pips=5, direction='LONG')
    backtester.add_grid("EUR_JPY", base_price=185.00, rung_spacing_pips=5, direction='SHORT')
    backtester.add_grid("USD_JPY", base_price=140.00, rung_spacing_pips=5, direction='LONG')
    

    results = backtester.run(df_merged)
    
    if not results.empty:
        print("\n--- Backtest Results ---")
        print(f"Total Trades: {len(results)}")
        print(f"Final Balance: {backtester.balance:.2f}")
        print(f"Final Equity: {backtester.equity:.2f}")
        print(f"Total Net Profit: {backtester.balance - 10000:.2f}")
        
        results.to_csv("grid_backtest_results.csv", index=False)
        print("Detailed results saved to grid_backtest_results.csv")
    else:
        print("No trades were executed.")
