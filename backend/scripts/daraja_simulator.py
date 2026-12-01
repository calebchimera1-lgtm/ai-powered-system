"""Safaricom Daraja simulator for demonstrations without Daraja credentials.

Run it next to the app (see docs/installation.md, "M-Pesa without credentials") and set
MPESA_API_BASE_URL to its address. Never use it in production: the API refuses to start.
Answers like Daraja: OAuth token, STK push accepted, then the customer "approves" after
5 seconds and the result is POSTed to the app's callback URL, like Safaricom does."""
import json, random, string, threading, time, urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

pending = {}

def code(n=10):
    return "".join(random.choice(string.ascii_uppercase + string.digits) for _ in range(n))

def complete(cid, req):
    time.sleep(5)
    body = {"Body": {"stkCallback": {
        "MerchantRequestID": req["mid"], "CheckoutRequestID": cid, "ResultCode": 0,
        "ResultDesc": "The service request is processed successfully.",
        "CallbackMetadata": {"Item": [
            {"Name": "Amount", "Value": req["amount"]},
            {"Name": "MpesaReceiptNumber", "Value": "TK" + code(8)},
            {"Name": "TransactionDate", "Value": int(datetime.now().strftime("%Y%m%d%H%M%S"))},
            {"Name": "PhoneNumber", "Value": int(req["phone"])}]}}}}
    pending[cid]["done"] = True
    r = urllib.request.Request(req["callback"], data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(r, timeout=10).read()
    except Exception as e:
        print("callback failed", e, flush=True)

class H(BaseHTTPRequestHandler):
    def _send(self, obj):
        out = json.dumps(obj).encode()
        self.send_response(200); self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
    def do_GET(self):
        self._send({"access_token": "sim-" + code(20), "expires_in": "3599"})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path.startswith("/mpesa/stkpush/"):
            cid, mid = "ws_CO_" + code(16), code(12)
            pending[cid] = {"done": False}
            threading.Thread(target=complete, args=(cid, {"mid": mid, "amount": body["Amount"], "phone": body["PhoneNumber"], "callback": body["CallBackURL"]}), daemon=True).start()
            return self._send({"MerchantRequestID": mid, "CheckoutRequestID": cid, "ResponseCode": "0",
                               "ResponseDescription": "Success. Request accepted for processing", "CustomerMessage": "Success. Request accepted for processing"})
        if self.path.startswith("/mpesa/stkpushquery/"):
            cid = body["CheckoutRequestID"]
            if pending.get(cid, {}).get("done"):
                return self._send({"ResponseCode": "0", "CheckoutRequestID": cid, "ResultCode": "0", "ResultDesc": "The service request is processed successfully."})
            return self._send({"errorCode": "500.001.1001", "errorMessage": "The transaction is being processed"})
        self._send({})
    def log_message(self, *a): pass

ThreadingHTTPServer(("0.0.0.0", 9100), H).serve_forever()
