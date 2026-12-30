from werkzeug.serving import make_server
import app

if __name__ == "__main__":
    app.init()
    with make_server("127.0.0.1", 5189, app.app, threaded=True) as server:
        print("AMPL Accounts | http://127.0.0.1:5189/", flush=True)
        print("Leave this window open. Ctrl+C stops Accounts.", flush=True)
        server.serve_forever()
