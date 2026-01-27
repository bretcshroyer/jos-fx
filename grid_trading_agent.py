import time
import logging
from datetime import datetime
from oanda_client import OandaClient
from portfolio_hedge import PortfolioHedge

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("grid_trading.log"),
        logging.StreamHandler()
    ]
)

def run_grid_agent():
    try:
        client = OandaClient()
        # Global drawdown kill-switch at 5%
        portfolio = PortfolioHedge(client, max_drawdown_pct=5.0)
        
        # Grid parameters: base_price, rung_spacing_pips, max_open_trades
        # These are starting placeholders; in production, these should be carefully chosen.
        # Initializing the three pairs in the loop
        portfolio.add_grid("EUR_USD", base_price=1.0500, rung_spacing_pips=5, max_open_trades=20)
        portfolio.add_grid("USD_JPY", base_price=150.00, rung_spacing_pips=5, max_open_trades=20)
        portfolio.add_grid("EUR_JPY", base_price=160.00, rung_spacing_pips=5, max_open_trades=20)

        logging.info("Starting Synthetic Loop Grid Agent...")
        
        # Need an initial price state
        previous_prices = portfolio.get_market_state()
        
        while True:
            # 1. Update global state and check risk
            # step() now calls sync_grids() internally
            result = portfolio.step(previous_prices)
            
            if result == "KILL":
                logging.error("Strategy killed due to risk limits.")
                break
                
            if result is None or isinstance(result, str):
                time.sleep(1)
                continue
                
            actions, current_prices = result
            
            # 2. Execute actions
            for action in actions:
                inst = action['instrument']
                grid = portfolio.grids[inst]
                signal = action['signal']
                
                # Double check rung availability (Ladder logic)
                if grid.is_rung_available(signal['index']):
                    # Check Max Open Trades per pair (simplified check)
                    if len(grid.active_rungs) >= grid.max_open_trades:
                        logging.warning(f"Max trades reached for {inst}. Skipping signal.")
                        continue

                    units = grid.calculate_units(base_units=1000, current_positions=client.get_open_positions())
                    
                    # Pip handling logic for Standard vs JPY pairs
                    pip_value = 0.01 if "JPY" in inst else 0.0001
                    tp_dist = 3 * pip_value
                    
                    if signal['action'] == 'LONG':
                        tp_price = action['price'] + tp_dist
                        side_units = units
                    else:
                        tp_price = action['price'] - tp_dist
                        side_units = -units

                    logging.info(f"SIGNAL: {inst} {signal['action']} at {action['price']} (Rung {signal['index']}). TP: {tp_price:.5f}")
                    
                    try:
                        response = client.create_market_order(
                            instrument=inst,
                            units=side_units,
                            tp_price=tp_price
                        )
                        trade_id = response.get('orderFillTransaction', {}).get('id')
                        if trade_id:
                            grid.occupy_rung(signal['index'], trade_id)
                    except Exception as e:
                        logging.error(f"Failed to place order for {inst}: {e}")

            # 3. Update previous state for next loop
            previous_prices = current_prices
            
            # Syncing: In production, we'd fetch all open trades here to release rungs
            # For this MVP, we need a mechanism to detect trade closure (TP/SL hit)
            
            time.sleep(2) # Poll every 2 seconds
            
    except KeyboardInterrupt:
        logging.info("Agent stopped by user.")
    except Exception as e:
        logging.critical(f"Agent crashed: {e}", exc_info=True)

if __name__ == "__main__":
    run_grid_agent()
