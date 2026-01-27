import logging
from oanda_client import OandaClient
from grid_manager import GridManager

class PortfolioHedge:
    def __init__(self, client: OandaClient, max_drawdown_pct=5.0):
        self.client = client
        self.max_drawdown_pct = max_drawdown_pct
        self.grids = {} # instrument -> GridManager
        
        # Kill switch state
        self.kill_switch_active = False

    def add_grid(self, instrument, base_price, rung_spacing_pips, max_open_trades=10):
        self.grids[instrument] = GridManager(instrument, base_price, rung_spacing_pips, max_open_trades)

    def calculate_nav_and_unrealized(self):
        summary = self.client.get_account_summary()
        balance = float(summary['balance'])
        unrealized_pl = float(summary['unrealizedPL'])
        nav = balance + unrealized_pl
        
        drawdown_pct = (abs(unrealized_pl) / balance) * 100 if balance > 0 and unrealized_pl < 0 else 0
        
        return nav, unrealized_pl, drawdown_pct

    def check_kill_switch(self):
        nav, unrealized_pl, drawdown_pct = self.calculate_nav_and_unrealized()
        
        if drawdown_pct >= self.max_drawdown_pct:
            logging.warning(f"KILL SWITCH TRIGGERED: Drawdown {drawdown_pct:.2f}% exceeds limit {self.max_drawdown_pct}%")
            self.kill_switch_active = True
            self.close_all_all_positions()
            return True
        return False

    def close_all_all_positions(self):
        """Emergency function to close all positions for all instruments."""
        positions = self.client.get_open_positions()
        for pos in positions:
            instrument = pos['instrument']
            # OANDA doesn't have a simple 'Close All', we have to create opposing orders
            # or use the position close endpoint.
            logging.info(f"Closing position for {instrument}")
            # Simplified: In a real implementation, call specific close endpoint or place opposing order
            # self.client.close_position(instrument)
            pass

    def get_market_state(self):
        """Fetches latest prices for all managed instruments."""
        prices = self.client.get_pricing(list(self.grids.keys()))
        return prices

    def monitor_danglers(self, current_positions):
        """
        Monitors for 'Dangler' imbalances across the three legs.
        $EUR/JPY = EUR/USD x USD/JPY$
        """
        position_counts = {}
        for inst in self.grids.keys():
            # Sum up net units for each instrument
            net_units = sum(int(p['long']['units']) + int(p['short']['units']) 
                           for p in current_positions if p['instrument'] == inst)
            position_counts[inst] = net_units

        logging.info(f"Dangler Status: {position_counts}")
        
        # User defined: Ensure total 'Dangler' loss doesn't exponentially outpace harvests.
        # This could involve comparing position counts or unrealized PL per instrument.
        # Placeholder for complex logic.
        return position_counts

    def step(self, previous_prices):
        """Main iterative step for the portfolio."""
        if self.kill_switch_active:
            return None
            
        nav, unrealized_pl, drawdown_pct = self.calculate_nav_and_unrealized()
        logging.info(f"NAV: {nav:.2f}, Unrealized PL: {unrealized_pl:.2f}, Drawdown: {drawdown_pct:.2f}%")

        if drawdown_pct >= self.max_drawdown_pct:
            logging.warning(f"KILL SWITCH TRIGGERED: Drawdown {drawdown_pct:.2f}%")
            self.kill_switch_active = True
            self.close_all_all_positions()
            return "KILL"
            
        self.sync_grids()
        
        current_prices = self.get_market_state()
        current_positions = self.client.get_open_positions()
        
        # Monitor danglers independently of signal generation
        self.monitor_danglers(current_positions)
        
        actions = []
        for instrument, grid in self.grids.items():
            if instrument not in current_prices or instrument not in previous_prices:
                continue
                
            curr_p = float(current_prices[instrument]['asks'][0]['price']) # Simplification: use ask for now
            prev_p = float(previous_prices[instrument]['asks'][0]['price'])
            
            signal = grid.check_signals(curr_p, prev_p)
            if signal:
                actions.append({
                    'instrument': instrument,
                    'signal': signal,
                    'price': curr_p
                })
        
        return actions, current_prices
