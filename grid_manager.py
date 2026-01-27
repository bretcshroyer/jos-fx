import logging

class GridManager:
    def __init__(self, instrument, base_price, rung_spacing_pips, max_open_trades=10, direction='LONG'):
        self.instrument = instrument
        self.base_price = base_price
        self.rung_spacing = rung_spacing_pips / 10000.0  # Convert pips to price
        self.max_open_trades = max_open_trades
        self.direction = direction.upper()
        
        # State tracking
        self.open_trades = [] # List of trade IDs or objects
        self.active_rungs = {} # rung_index -> trade_info
        
        logging.info(f"GridManager initialized for {instrument} at base {base_price} ({self.direction})")

    def calculate_units(self, base_units, current_positions):
        """
        PositionSizer logic: ensures each trade has a slightly different size to 
        satisfy OANDA's unique trade requirement.
        """
        # Count current long/short positions for this instrument
        direction_unit_counts = [abs(int(p['units'])) for p in current_positions if p['instrument'] == self.instrument]
        
        new_units = base_units
        while new_units in direction_unit_counts:
            new_units += 1
            
        return new_units

    def get_nearest_rungs(self, current_price):
        """Calculates the rungs above and below the current price."""
        relative_price = current_price - self.base_price
        rung_index = round(relative_price / self.rung_spacing)
        
        current_rung_price = self.base_price + (rung_index * self.rung_spacing)
        next_rung_up = current_rung_price + self.rung_spacing
        next_rung_down = current_rung_price - self.rung_spacing
        
        return {
            'current': current_rung_price,
            'up': next_rung_up,
            'down': next_rung_down,
            'index': rung_index
        }

    def check_signals(self, current_price, previous_price):
        """
        Logic for crossing a rung.
        LONG: Crossing level UPWARD (previous < rung <= current)
        SHORT: Crossing level DOWNWARD (previous > rung >= current)
        """
        relative_price = current_price - self.base_price
        rung_index = int(relative_price / self.rung_spacing)
        rung_level = self.base_price + (rung_index * self.rung_spacing)
        
        if self.direction == 'LONG':
            # Cross UPWARD thru a rung
            if previous_price < rung_level <= current_price:
                return {'action': 'LONG', 'rung': rung_level, 'index': rung_index}
        else:
            # Cross DOWNWARD thru a rung
            # For shorting, we check if we cross the rung above the current integer division?
            # Or just check the rung_level we are adjacent to.
            # int() rounds towards zero. For positive prices, it's floor().
            # Let's be more precise. We want to catch ANY integer multiple of rung_spacing.
            
            # Simple way: check if an integer exists between prev and curr / spacing
            prev_idx = previous_price / self.rung_spacing
            curr_idx = current_price / self.rung_spacing
            
            # If we are crossing a rung DOWNWARD
            # prev_idx > floor(prev_idx) >= curr_idx
            rung_idx_down = int(previous_price / self.rung_spacing)
            rung_level_down = rung_idx_down * self.rung_spacing
            
            if previous_price > rung_level_down >= current_price:
                return {'action': 'SHORT', 'rung': rung_level_down, 'index': rung_idx_down}
            
        return None

    def update_state(self, open_trade_ids):
        """
        Syncs the internal state with OANDA.
        Releases rungs for trades that are no longer in the open_trade_ids list.
        """
        # Create a copy to iterate while modifying
        active_copy = list(self.active_rungs.items())
        
        for rung_index, trade_id in active_copy:
            # If our tracked trade_id isn't in the open list, it closed (TP hit)
            if trade_id not in open_trade_ids:
                logging.info(f"Detected closure of trade {trade_id} for {self.instrument}. Releasing rung {rung_index}.")
                del self.active_rungs[rung_index]

    def is_rung_available(self, rung_index):
        return rung_index not in self.active_rungs

    def occupy_rung(self, rung_index, trade_id):
        self.active_rungs[rung_index] = trade_id
        logging.info(f"Rung {rung_index} occupied by trade {trade_id} for {self.instrument}")

    def release_rung(self, trade_id):
        # Reverse lookup to find and remove the rung
        rungs_to_remove = [idx for idx, t_id in self.active_rungs.items() if t_id == trade_id]
        for idx in rungs_to_remove:
            del self.active_rungs[idx]
            logging.info(f"Rung {idx} for {self.instrument} is now available (Trade {trade_id} closed)")
