import time
import logging
from grid_reload import get_live_activity, reload_grid
import grid_db_manager
from oanda_client import OandaClient

# Configure logging
logging.basicConfig(
    level=logging.INFO, 
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("monitor.log"),
        logging.StreamHandler()
    ]
)

def run_monitor(interval=60):
    """
    Main loop to run grid reload tasks periodically.
    """
    logging.info("Starting Grid Monitor...")
    grid_db_manager.init_db()
    client = OandaClient(config_section='oanda-demo')
    
    try:
        while True:
            logging.info("--- Starting Monitor Cycle ---")
            try:
                # 1. Log Account Metrics
                grid_db_manager.log_account_metrics(client)

                # 2. Check monitor status for trading
                with grid_db_manager.get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT value FROM monitor_config WHERE key = 'status'")
                    row = cursor.fetchone()
                    if not row or row[0] != 'running':
                        logging.info("Monitor is paused. Skipping cycle.")
                        time.sleep(10)
                        continue

                logging.info("Checking for live activity...")
                get_live_activity()
                
                logging.info("Reloading grid...")
                reload_grid()
                
            except Exception as e:
                logging.error(f"Error during monitor cycle: {e}")
            
            logging.info(f"Cycle complete. Sleeping for {interval} seconds...")
            time.sleep(interval)
            
    except KeyboardInterrupt:
        logging.info("Monitor stopped by user.")
    except Exception as e:
        logging.error(f"Unexpected error in monitor loop: {e}")

if __name__ == "__main__":
    run_monitor()
