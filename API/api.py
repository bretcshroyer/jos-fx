from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import grid_db_manager
import sqlite3
import json
from datetime import datetime
from oanda_client import OandaClient

app = FastAPI()

# Enable CORS for frontend interaction
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class RungUpdate(BaseModel):
    instrument: str
    units: int
    new_units: int

@app.get("/grid/status")
def get_grid_status():
    """Returns the current state of grid orders."""
    with grid_db_manager.get_connection() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM grid_orders ORDER BY price DESC")
        orders = [dict(row) for row in cursor.fetchall()]
        return orders

@app.get("/grid/activity")
def get_grid_activity():
    """Returns recent grid activity."""
    with grid_db_manager.get_connection() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM grid_activity ORDER BY timestamp DESC LIMIT 50")
        activity = [dict(row) for row in cursor.fetchall()]
        return activity

@app.get("/account/metrics")
def get_account_metrics():
    """Returns historical account metrics for graphing."""
    with grid_db_manager.get_connection() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM account_metrics ORDER BY timestamp DESC LIMIT 100")
        metrics = [dict(row) for row in cursor.fetchall()]
        return metrics[::-1] # Return in chronological order

@app.get("/monitor/status")
def get_monitor_status():
    """Returns current monitor status (running/stopped)."""
    with grid_db_manager.get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM monitor_config WHERE key = 'status'")
        row = cursor.fetchone()
        return {"status": row[0] if row else "unknown"}

@app.post("/monitor/toggle")
def toggle_monitor():
    """Toggles the monitor status."""
    with grid_db_manager.get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM monitor_config WHERE key = 'status'")
        row = cursor.fetchone()
        current_status = row[0] if row else "stopped"
        new_status = "stopped" if current_status == "running" else "running"
        cursor.execute("UPDATE monitor_config SET value = ? WHERE key = 'status'", (new_status,))
        conn.commit()
        return {"status": new_status}

@app.post("/grid/update_rung")
def update_rung(update: RungUpdate):
    """Updates unit size for a specific rung."""
    with grid_db_manager.get_connection() as conn:
        cursor = conn.cursor()
        # Update both pending and active rungs (logic for 'at next reload' handled by monitor)
        cursor.execute('''
            UPDATE grid_orders 
            SET units = ?, updated_at = ? 
            WHERE instrument = ? AND units = ?
        ''', (update.new_units, datetime.now().isoformat(), update.instrument, update.units))
        conn.commit()
    return {"message": "Rung updated successfully"}

@app.get("/account/summary")
def get_account_summary():
    """Fetches real-time account summary from OANDA."""
    client = OandaClient(config_section='oanda-demo')
    return client.get_account_summary()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
