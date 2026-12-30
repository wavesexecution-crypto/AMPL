import os,psycopg
def connect():
 return psycopg.connect(os.environ['AMPL_DATABASE'],connect_timeout=10)
