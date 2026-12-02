# ==============================================================
# = Library.....: lb_connection                                =
# = Description.: Connessione al terminale di pesatura         =
# =               (seriale o TCP client)                       =
# = Author......: Riccardo Meggiolaro                          =
# --------------------------------------------------------------
# Le classi espongono la stessa interfaccia minima di
# serial.Serial usata dal resto del programma:
#   readline() -> bytes   (b"" in caso di timeout)
#   write(bytes)
#   close()
#   is_open()
# L'implementazione TCP prende spunto da TcpWithoutControls
# del progetto in-out (libs/lb_system.py).
# ==============================================================
import os
import select
import socket
import threading
import time

import serial

import lb_config
import lb_log

CONNECTION_SERIAL = "serial"
CONNECTION_TCP = "tcp"
CONNECTION_TYPES = (CONNECTION_SERIAL, CONNECTION_TCP)

DEFAULT_TCP = {"ip": "", "port": 0, "timeout": 1}

# serializza apertura/chiusura tra mainloop e webservice
_open_lock = threading.RLock()


class SerialConnection:
	type = CONNECTION_SERIAL

	def __init__(self, port_name, baudrate=9600, timeout=1):
		self.port_name = port_name
		self.baudrate = baudrate
		self.timeout = timeout
		self.conn = None

	def open(self):
		self.conn = serial.Serial(self.port_name, self.baudrate, timeout=self.timeout)
		return True

	def is_open(self):
		try:
			return self.conn is not None and self.conn.is_open
		except Exception:
			return False

	def readline(self):
		if self.conn is None:
			raise ConnectionError("Porta seriale non aperta")
		return self.conn.readline()

	def write(self, data):
		if self.conn is None:
			raise ConnectionError("Porta seriale non aperta")
		return self.conn.write(data)

	def close(self):
		try:
			if self.conn is not None:
				self.conn.close()
		except Exception:
			pass
		self.conn = None

	def describe(self):
		return f"seriale {self.port_name}@{self.baudrate}"


class TcpConnection:
	type = CONNECTION_TCP

	def __init__(self, ip, port, timeout=1):
		self.ip = ip
		self.port = int(port)
		self.timeout = float(timeout) if timeout else 1
		self.conn = None
		self._buffer = b""
		self._lock = threading.Lock()

	def open(self):
		self.close()
		sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
		sock.settimeout(self.timeout)
		try:
			sock.connect((self.ip, self.port))
			# keepalive per accorgersi di cavi scollegati / convertitori spenti
			sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
			for opt, val in (("TCP_KEEPIDLE", 5), ("TCP_KEEPINTVL", 2), ("TCP_KEEPCNT", 3)):
				if hasattr(socket, opt):
					sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, opt), val)
		except Exception:
			sock.close()
			raise
		self.conn = sock
		self._buffer = b""
		return True

	def is_open(self):
		return self.conn is not None

	def _drop(self):
		try:
			if self.conn is not None:
				self.conn.close()
		except Exception:
			pass
		self.conn = None
		self._buffer = b""

	def readline(self):
		"""Legge una riga terminata da \\n. Ritorna b"" se entro il timeout
		non arriva una riga completa (i dati parziali restano nel buffer)."""
		deadline = time.monotonic() + self.timeout
		while b"\n" not in self._buffer:
			# copia locale: la connessione può essere chiusa da un altro thread
			sock = self.conn
			if sock is None:
				raise ConnectionError(f"TCP {self.ip}:{self.port} non connesso")
			remaining = deadline - time.monotonic()
			if remaining <= 0:
				return b""
			try:
				readable, _, _ = select.select([sock], [], [], remaining)
				if not readable:
					return b""
				chunk = sock.recv(4096)
			except (OSError, ValueError) as e:
				self._drop()
				raise ConnectionError(f"TCP {self.ip}:{self.port} errore lettura: {e}")
			if not chunk:
				self._drop()
				raise ConnectionError(f"TCP {self.ip}:{self.port} connessione chiusa dal terminale")
			self._buffer += chunk
		line, _, self._buffer = self._buffer.partition(b"\n")
		return line + b"\n"

	def write(self, data):
		with self._lock:
			sock = self.conn
			if sock is None:
				raise ConnectionError(f"TCP {self.ip}:{self.port} non connesso")
			try:
				sock.sendall(data)
			except OSError as e:
				self._drop()
				raise ConnectionError(f"TCP {self.ip}:{self.port} errore scrittura: {e}")
		return len(data)

	def close(self):
		if self.conn is not None:
			try:
				self.conn.shutdown(socket.SHUT_RDWR)
			except Exception:
				pass
		self._drop()

	def describe(self):
		return f"TCP {self.ip}:{self.port}"


# ==== Helpers basati su lb_config.setup ======================

def get_settings():
	"""Ritorna (connection_type, tcp_settings) con i default applicati."""
	sm = lb_config.setup["settings_machine"]
	conn_type = sm.get("connection_type") or CONNECTION_SERIAL
	if conn_type not in CONNECTION_TYPES:
		conn_type = CONNECTION_SERIAL
	tcp = dict(DEFAULT_TCP)
	tcp.update(sm.get("tcp") or {})
	return conn_type, tcp


def is_configured():
	conn_type, tcp = get_settings()
	if conn_type == CONNECTION_TCP:
		return bool(tcp["ip"]) and int(tcp["port"] or 0) > 0
	return bool(lb_config.nome_seriale)


def build():
	"""Crea (senza aprirla) la connessione descritta nel setup, oppure None."""
	if not is_configured():
		return None
	conn_type, tcp = get_settings()
	if conn_type == CONNECTION_TCP:
		return TcpConnection(tcp["ip"], tcp["port"], tcp["timeout"])
	baudrate = lb_config.setup["settings_machine"].get("baudrate", 9600)
	return SerialConnection(lb_config.nome_seriale, baudrate, lb_config.timeRead)


def open_from_setup():
	"""Chiude la connessione attuale e ne apre una nuova secondo il setup.
	Solleva un'eccezione se l'apertura fallisce."""
	with _open_lock:
		close_current()
		conn = build()
		if conn is None:
			raise ConnectionError("Connessione alla pesa non configurata")
		conn.open()
		lb_config.seriale = conn
		return conn


def close_current():
	with _open_lock:
		conn = lb_config.seriale
		if conn and hasattr(conn, "close"):
			try:
				conn.close()
			except Exception:
				pass
		lb_config.seriale = ""


_last_reconnect_error = None


def ensure_ready():
	"""Usata dal mainloop: True se si può leggere dalla pesa.
	Per la seriale verifica che il device esista; per il TCP tenta la
	riconnessione automatica se la connessione è caduta."""
	conn_type, _ = get_settings()
	if conn_type == CONNECTION_SERIAL:
		return not (lb_config.nome_seriale and not os.path.exists(lb_config.nome_seriale))
	if not is_configured():
		return False
	with _open_lock:
		# ricontrollo sotto lock: il webservice potrebbe aver appena riaperto
		conn = lb_config.seriale
		if isinstance(conn, TcpConnection) and conn.is_open():
			return True
		return _reconnect()


def _reconnect():
	global _last_reconnect_error
	try:
		conn = open_from_setup()
		lb_log.info("Riconnesso a " + conn.describe())
		_last_reconnect_error = None
		return True
	except Exception as e:
		msg = str(e)
		if msg != _last_reconnect_error:
			lb_log.error("Connessione TCP alla pesa fallita: " + msg)
			_last_reconnect_error = msg
		return False
