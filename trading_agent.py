import pandas as pd
import pandas_ta as ta
import oandapyV20
import oandapyV20.endpoints.instruments as instruments
import oandapyV20.endpoints.orders as orders
import oandapyV20.endpoints.accounts as accounts
import oandapyV20.endpoints.pricing as pricing
import oandapyV20.endpoints.positions as positions
import configparser
import time
from datetime import datetime
import json

def get_account_summary(client, account_id):
    r = accounts.AccountSummary(account_id)
    client.request(r)
    return r.response['account']

def get_open_positions(client, account_id):
    r = positions.OpenPositions(account_id)
    client.request(r)
    return r.response['positions']

def get_pricing_info(client, account_id, instrument):
    params = {"instruments": instrument}
    r = pricing.PricingInfo(account_id, params=params)
    client.request(r)
    return r.response['prices'][0]

def fetch_candles(client, instrument, granularity, count=50):
    params = {"granularity": granularity, "count": count, "price": "MBA"}
    r = instruments.InstrumentsCandles(instrument, params=params)
    client.request(r)
    
    candles = []
    for candle in r.response['candles']:
        if candle['complete']:
            candles.append({
                'time': candle['time'],
                'open': float(candle['mid']['o']),
                'high': float(candle['mid']['h']),
                'low': float(candle['mid']['l']),
                'close': float(candle['mid']['c']),
                'bid_c': float(candle['bid']['c']),
                'ask_c': float(candle['ask']['c'])
            })
    return pd.DataFrame(candles)

def place_order(client, account_id, instrument, units, side, tp_price, sl_price):
    order_type = "MARKET"
    # Convert units to string and handle side
    units_str = str(int(units)) if side == "long" else str(-int(units))
    
    order_data = {
        "order": {
            "type": order_type,
            "instrument": instrument,
            "units": units_str,
            "timeInForce": "FOK",
            "positionFill": "DEFAULT",
            "takeProfitOnFill": {"price": f"{tp_price:.5f}"},
            "stopLossOnFill": {"price": f"{sl_price:.5f}"}
        }
    }
    
    r = orders.OrderCreate(account_id, data=order_data)
    client.request(r)
    return r.response

def run_agent():
    config = configparser.ConfigParser()
    config.read('../config/config_v20.ini')
    accountID = config['oanda-demo']['account_id']
    access_token = config['oanda-demo']['api_key']
    client = oandapyV20.API(access_token=access_token)
    
    instrument = "EUR_USD"
    granularity = "M5" # Strategy is on 5m chart
    
    print(f"Starting Trading Agent for {instrument} ({granularity})")
    
    while True:
        try:
            # 1. Check if we have an open position for this instrument
            open_pos = get_open_positions(client, accountID)
            has_position = False
            for pos in open_pos:
                if pos['instrument'] == instrument:
                    # OANDA might return non-zero long or short units
                    if int(pos['long']['units']) != 0 or int(pos['short']['units']) != 0:
                        has_position = True
                        break
            
            if has_position:
                print(f"[{datetime.now()}] Position already open. Waiting...")
            else:
                # 2. Fetch candles and calculate MACD
                df = fetch_candles(client, instrument, granularity)
                macd = df.ta.macd(fast=12, slow=26, signal=9)
                
                # Check for cross on the most recent completed candles
                # (Last two rows are confirmed completed)
                macd_col = [col for col in macd.columns if col.startswith('MACD_')][0]
                signal_col = [col for col in macd.columns if col.startswith('MACDs_')][0]
                
                m_prev = macd[macd_col].iloc[-2]
                s_prev = macd[signal_col].iloc[-2]
                m_curr = macd[macd_col].iloc[-1]
                s_curr = macd[signal_col].iloc[-1]
                
                long_signal = m_prev <= s_prev and m_curr > s_curr
                short_signal = m_prev >= s_prev and m_curr < s_curr
                
                if long_signal or short_signal:
                    print(f"[{datetime.now()}] Signal Detected: {'Long' if long_signal else 'Short'}")
                    
                    # 3. Get pricing and calculate TP/SL/Sizing
                    price_info = get_pricing_info(client, accountID, instrument)
                    bid = float(price_info['bids'][0]['price'])
                    ask = float(price_info['asks'][0]['price'])
                    spread = ask - bid
                    
                    account = get_account_summary(client, accountID)
                    balance = float(account['balance'])
                    
                    target_profit_amount = balance * 0.0025
                    tp_dist = 2 * spread
                    sl_dist = 3 * spread
                    units = target_profit_amount / tp_dist
                    
                    if long_signal:
                        tp_price = ask + tp_dist
                        sl_price = ask - sl_dist
                        side = "long"
                    else:
                        tp_price = bid - tp_dist
                        sl_price = bid + sl_dist
                        side = "short"
                    
                    print(f"Placing {side} order: Units={int(units)}, TP={tp_price:.5f}, SL={sl_price:.5f}")
                    response = place_order(client, accountID, instrument, units, side, tp_price, sl_price)
                    print(f"Order Response: {json.dumps(response, indent=2)}")
                else:
                    # print(f"[{datetime.now()}] No signal. MACD: {m_curr:.5f}, Signal: {s_curr:.5f}")
                    pass
                    
            # 4. Wait until the next check (e.g., 30 seconds)
            time.sleep(30)
            
        except Exception as e:
            print(f"Error in agent loop: {e}")
            time.sleep(10)

if __name__ == "__main__":
    run_agent()
