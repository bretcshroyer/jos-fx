import time
import logging
from oanda_client import OandaClient
from grid_db_manager import sync_grid_orders, init_db

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("monitor.log"),
        logging.StreamHandler()
    ]
)

# Configuration
INSTRUMENTS = ['EUR_USD']  # Add more instruments as needed
#INSTRUMENTS = ['EUR_USD','EUR_JPY','USD_JPY']  # Add more instruments as needed

INTERVAL_SECONDS = 60
CONFIG_SECTION = 'oanda-demo' # Or 'oanda-live'

def main():
    logging.info("Starting Grid Monitor...")
    
    # Initialize DB (creates table/adds column if needed)
    init_db()
    
    # Initialize OANDA Client
    try:
        client = OandaClient(config_section=CONFIG_SECTION)
    except Exception as e:
        logging.error(f"Failed to initialize OandaClient: {e}")
        return

    logging.info(f"Monitoring instruments: {', '.join(INSTRUMENTS)}")
    logging.info(f"Sync interval: {INTERVAL_SECONDS} seconds")

    try:
        while True:
            start_time = time.time()
            
            for instrument in INSTRUMENTS:
                try:
                    sync_grid_orders(client, instrument)
                except Exception as e:
                    logging.error(f"Error syncing {instrument}: {e}")
            
            # Calculate sleep time to maintain a consistent interval
            elapsed = time.time() - start_time
            sleep_time = max(0, INTERVAL_SECONDS - elapsed)
            
            if sleep_time > 0:
                time.sleep(sleep_time)
                
    except KeyboardInterrupt:
        logging.info("Monitor stopped by user.")
    except Exception as e:
        logging.error(f"Monitor crashed: {e}")

if __name__ == "__main__":
    main()
