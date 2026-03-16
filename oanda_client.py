import os
import oandapyV20
import oandapyV20.endpoints.instruments as instruments
import oandapyV20.endpoints.orders as orders
import oandapyV20.endpoints.accounts as accounts
import oandapyV20.endpoints.pricing as pricing
import oandapyV20.endpoints.positions as positions
import oandapyV20.endpoints.trades as trades
import oandapyV20.endpoints.transactions as transactions
import configparser
import pandas as pd
import logging

class OandaClient:
    def __init__(self, config_path='../config/config_v20.ini', config_section='oanda-demo'):
        if not os.path.isabs(config_path):
            # Resolve relative to the file where OandaClient is defined
            base_dir = os.path.dirname(os.path.abspath(__file__))
            config_path = os.path.abspath(os.path.join(base_dir, config_path))
            
        config = configparser.ConfigParser()
        config.read(config_path)
        if config_section not in config:
             raise ValueError(f"Section {config_section} not found in {config_path}")
        self.account_id = config[config_section]['account_id']
        self.access_token = config[config_section]['api_key']
        self.client = oandapyV20.API(access_token=self.access_token)
        logging.info(f"OandaClient initialized for account: {self.account_id} using section: {config_section}")

    def request(self, endpoint):
        try:
            return self.client.request(endpoint)
        except Exception as e:
            logging.error(f"API Request failed: {e}")
            raise

    def get_account_summary(self):
        r = accounts.AccountSummary(self.account_id)
        self.request(r)
        return r.response['account']

    def get_pricing(self, instruments_list):
        params = {"instruments": ",".join(instruments_list)}
        r = pricing.PricingInfo(self.account_id, params=params)
        self.request(r)
        return {price['instrument']: price for price in r.response['prices']}

    def get_candles(self, instrument, granularity, count=50):
        params = {"granularity": granularity, "count": count, "price": "MBA"}
        r = instruments.InstrumentsCandles(instrument, params=params)
        self.request(r)
        return r.response['candles']

    def get_open_positions(self):
        r = positions.OpenPositions(self.account_id)
        self.request(r)
        return r.response['positions']

    def get_open_trades(self):
        r = trades.OpenTrades(self.account_id)
        self.request(r)
        return r.response['trades']

    def create_order(self, order_data):
        """Generic order creation method"""
        r = orders.OrderCreate(self.account_id, data=order_data)
        self.request(r)
        return r.response

    def create_market_order(self, instrument, units, tp_price=None, sl_price=None, price_bound=None):
        order_data = {
            "order": {
                "type": "MARKET",
                "instrument": instrument,
                "units": str(units),
                "timeInForce": "FOK",
                "positionFill": "DEFAULT"
            }
        }
        if tp_price:
            order_data["order"]["takeProfitOnFill"] = {"price": f"{tp_price:.5f}"}
        if sl_price:
            order_data["order"]["stopLossOnFill"] = {"price": f"{sl_price:.5f}"}
        if price_bound:
            order_data["order"]["priceBound"] = f"{price_bound:.5f}"

        return self.create_order(order_data)

    def get_pending_orders(self, instrument=None):
        """Fetch all pending orders for an account, optionally filtered by instrument."""
        r = orders.OrdersPending(self.account_id)
        self.request(r)
        pending_orders = r.response.get('orders', [])
        if instrument:
            pending_orders = [o for o in pending_orders if o.get('instrument') == instrument]
        return pending_orders

    def get_order_details(self, order_id):
        """Fetch details of a specific order."""
        r = orders.OrderDetails(self.account_id, orderID=order_id)
        self.request(r)
        return r.response.get('order', {})

    def get_transaction_details(self, transaction_id):
        """Fetch details of a specific transaction."""
        r = transactions.TransactionDetails(self.account_id, transactionID=transaction_id)
        self.request(r)
        return r.response.get('transaction', {})

    def get_transactions(self, since_id=None):
        """Fetch account transactions since a specific ID."""
        params = {}
        if since_id:
            params["id"] = str(since_id)
        r = transactions.TransactionsSinceID(self.account_id, params=params)
        self.request(r)
        return r.response.get('transactions', [])
