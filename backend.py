import json
import sqlite3
import struct
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

DB_PATH = "trace.db"
BIN_PATH = "trace.bin"
BASELINE_DB = "baseline.db"
BASELINE_BIN = "baseline.bin"

EVT_IRQ_ENTER = 1
EVT_IRQ_EXIT = 2
EVT_VAR_WRITE = 3
EVT_MEM_SNAP = 4
EVT_LOG = 5
EVT_FAULT = 6

HDR_STRUCT = struct.Struct("<2sIQBH")


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        DROP TABLE IF EXISTS events;
        DROP TABLE IF EXISTS var_states;
        DROP TABLE IF EXISTS memory_snapshots;
        DROP TABLE IF EXISTS sessions;

        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            arch TEXT DEFAULT 'arm-cortex-m',
            clock_hz INTEGER DEFAULT 168000000
        );

        CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY,
            session_id INTEGER NOT NULL,
            cycles INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            name TEXT NOT NULL,
            payload_json TEXT,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        );

        CREATE TABLE IF NOT EXISTS var_states (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            seq INTEGER NOT NULL,
            var_name TEXT NOT NULL,
            addr TEXT NOT NULL,
            type_name TEXT NOT NULL,
            value_repr TEXT NOT NULL,
            raw_hex TEXT
        );

        CREATE TABLE IF NOT EXISTS memory_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            seq INTEGER NOT NULL,
            region_name TEXT NOT NULL,
            base_addr TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            data_blob BLOB NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_events_seq ON events(seq);
        CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type);
        CREATE INDEX IF NOT EXISTS idx_var_seq ON var_states(seq, var_name);
        CREATE INDEX IF NOT EXISTS idx_mem_seq ON memory_snapshots(seq, region_name);
        """
    )
    conn.commit()


def ingest_binary(bin_path: str = BIN_PATH, db_path: str = DB_PATH, session_label: str = "trace.bin session") -> dict[str, Any]:
    conn = sqlite3.connect(db_path)
    init_schema(conn)
    cur = conn.cursor()

    cur.execute(
        "INSERT INTO sessions (name, created_at, arch, clock_hz) VALUES (?, ?, ?, ?)",
        (session_label, datetime.now(timezone.utc).isoformat(), "host-sim / arm-cortex-m", 168000000),
    )
    session_id = cur.lastrowid

    addr_size = struct.calcsize("P")
    raw = Path(bin_path).read_bytes()
    pos = 0
    total_events = 0

    while pos + HDR_STRUCT.size <= len(raw):
        magic, seq, cycles, etype, length = HDR_STRUCT.unpack_from(raw, pos)
        pos += HDR_STRUCT.size
        if magic != b"TT":
            raise ValueError(f"Bad magic at offset {pos - HDR_STRUCT.size}: {magic!r}")
        payload = raw[pos : pos + length]
        pos += length

        if etype == EVT_IRQ_ENTER:
            name = payload.decode("utf-8", errors="replace")
            cur.execute(
                "INSERT INTO events (seq, session_id, cycles, event_type, name, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                (seq, session_id, cycles, "IRQ_ENTER", name, None),
            )
        elif etype == EVT_IRQ_EXIT:
            name = payload.decode("utf-8", errors="replace")
            cur.execute(
                "INSERT INTO events (seq, session_id, cycles, event_type, name, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                (seq, session_id, cycles, "IRQ_EXIT", name, None),
            )
        elif etype == EVT_LOG:
            msg = payload.decode("utf-8", errors="replace")
            cur.execute(
                "INSERT INTO events (seq, session_id, cycles, event_type, name, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                (seq, session_id, cycles, "LOG", msg, json.dumps({"msg": msg})),
            )
        elif etype == EVT_FAULT:
            (flen,) = struct.unpack_from("<H", payload, 0)
            fname = payload[2 : 2 + flen].decode("utf-8", errors="replace")
            (code,) = struct.unpack_from("<i", payload, 2 + flen)
            cur.execute(
                "INSERT INTO events (seq, session_id, cycles, event_type, name, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                (seq, session_id, cycles, "FAULT", fname, json.dumps({"code": code})),
            )
        elif etype == EVT_VAR_WRITE:
            (nlen,) = struct.unpack_from("<H", payload, 0)
            off = 2
            var_name = payload[off : off + nlen].decode("utf-8", errors="replace")
            off += nlen
            (uaddr,) = struct.unpack_from("<Q" if addr_size == 8 else "<I", payload, off)
            off += addr_size
            (val,) = struct.unpack_from("<i", payload, off)
            raw_val_bytes = payload[off : off + 4]
            addr_hex = f"0x{uaddr:08X}"
            cur.execute(
                "INSERT INTO events (seq, session_id, cycles, event_type, name, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                (seq, session_id, cycles, "VAR_WRITE", var_name, json.dumps({"value": val, "addr": addr_hex})),
            )
            cur.execute(
                "INSERT INTO var_states (seq, var_name, addr, type_name, value_repr, raw_hex) VALUES (?, ?, ?, ?, ?, ?)",
                (seq, var_name, addr_hex, "int32_t", str(val), raw_val_bytes.hex().upper()),
            )
        elif etype == EVT_MEM_SNAP:
            (rlen,) = struct.unpack_from("<H", payload, 0)
            off = 2
            region = payload[off : off + rlen].decode("utf-8", errors="replace")
            off += rlen
            base_addr, size_bytes = struct.unpack_from("<II", payload, off)
            off += 8
            blob = raw[pos : pos + size_bytes]
            pos += size_bytes
            base_hex = f"0x{base_addr:08X}"
            cur.execute(
                "INSERT INTO events (seq, session_id, cycles, event_type, name, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                (seq, session_id, cycles, "MEM_SNAP", region, json.dumps({"base_addr": base_hex, "size_bytes": size_bytes})),
            )
            cur.execute(
                "INSERT INTO memory_snapshots (seq, region_name, base_addr, size_bytes, data_blob) VALUES (?, ?, ?, ?, ?)",
                (seq, region, base_hex, size_bytes, sqlite3.Binary(blob)),
            )

        total_events += 1

    conn.commit()
    max_seq = cur.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
    conn.close()
    return {"ingested_events": total_events, "max_seq": max_seq}


class ReplayEngine:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path)
        c.row_factory = sqlite3.Row
        return c

    def get_timeline(self, start_seq: int = 1, end_seq: int = 500) -> dict[str, Any]:
        c = self._conn()
        max_seq = int(c.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM events").fetchone()["m"])
        rows = c.execute(
            """
            SELECT seq, cycles, event_type, name, payload_json
            FROM events
            WHERE seq BETWEEN ? AND ?
            ORDER BY seq ASC
            """,
            (start_seq, min(end_seq, max(1, max_seq))),
        ).fetchall()
        fault_seqs = [
            int(r["seq"])
            for r in c.execute("SELECT seq FROM events WHERE event_type = 'FAULT' ORDER BY seq ASC").fetchall()
        ]
        c.close()
        return {"max_seq": max_seq, "fault_seqs": fault_seqs, "events": [dict(r) for r in rows]}

    def _snapshot_maps(self, c: sqlite3.Connection, target_seq: int) -> tuple[dict[str, dict], dict[str, dict]]:
        if target_seq <= 0:
            return {}, {}
        var_rows = c.execute(
            """
            SELECT v.var_name, v.addr, v.type_name, v.value_repr, v.raw_hex, v.seq
            FROM var_states v
            INNER JOIN (
                SELECT var_name, MAX(seq) AS max_seq
                FROM var_states
                WHERE seq <= ?
                GROUP BY var_name
            ) latest
            ON v.var_name = latest.var_name AND v.seq = latest.max_seq
            ORDER BY v.var_name ASC
            """,
            (target_seq,),
        ).fetchall()

        mem_rows = c.execute(
            """
            SELECT m.region_name, m.base_addr, m.size_bytes, m.data_blob, m.seq
            FROM memory_snapshots m
            INNER JOIN (
                SELECT region_name, MAX(seq) AS max_seq
                FROM memory_snapshots
                WHERE seq <= ?
                GROUP BY region_name
            ) latest
            ON m.region_name = latest.region_name AND m.seq = latest.max_seq
            ORDER BY m.region_name ASC
            """,
            (target_seq,),
        ).fetchall()

        vars_map = {r["var_name"]: dict(r) for r in var_rows}
        mems_map = {r["region_name"]: dict(r) for r in mem_rows}
        return vars_map, mems_map

    def get_state_at(self, seq: int, compare_from: int | None = None) -> dict[str, Any]:
        c = self._conn()
        max_seq = int(c.execute("SELECT COALESCE(MAX(seq), 0) AS m FROM events").fetchone()["m"])
        ev = c.execute(
            "SELECT seq, cycles, event_type, name, payload_json FROM events WHERE seq = ?",
            (seq,),
        ).fetchone()
        if not ev:
            ev = c.execute(
                "SELECT seq, cycles, event_type, name, payload_json FROM events WHERE seq <= ? ORDER BY seq DESC LIMIT 1",
                (seq,),
            ).fetchone()

        vars_map, mems_map = self._snapshot_maps(c, seq)
        ref_seq = max(0, seq - 1) if compare_from is None else max(0, compare_from)
        prev_vars, prev_mems = self._snapshot_maps(c, ref_seq)

        changed_vars = []
        for name, cur_v in vars_map.items():
            old_v = prev_vars.get(name)
            old_val = old_v["value_repr"] if old_v else None
            if old_val != cur_v["value_repr"]:
                changed_vars.append({
                    "var_name": name,
                    "from": old_val,
                    "to": cur_v["value_repr"],
                })

        snapshots = []
        changed_bytes = {}
        for rname, m in mems_map.items():
            blob: bytes = m["data_blob"]
            prev_blob: bytes = prev_mems.get(rname, {}).get("data_blob", b"")
            diff_indices = [
                i for i in range(len(blob))
                if i >= len(prev_blob) or prev_blob[i] != blob[i]
            ]
            changed_bytes[rname] = diff_indices
            snapshots.append({
                "region_name": rname,
                "base_addr": m["base_addr"],
                "size_bytes": m["size_bytes"],
                "snapshot_seq": m["seq"],
                "hex_preview": blob[:128].hex(" "),
                "changed_byte_indices": diff_indices,
            })

        c.close()
        return {
            "seq": seq,
            "ref_seq": ref_seq,
            "max_seq": max_seq,
            "event": dict(ev) if ev else None,
            "variables": list(vars_map.values()),
            "memory_snapshots": snapshots,
            "changed_vars": changed_vars,
            "changed_bytes": changed_bytes,
        }


ENGINE = ReplayEngine(DB_PATH)


def run_regression_check(baseline_db: str = BASELINE_DB, actual_db: str = DB_PATH) -> dict[str, Any]:
    if not Path(baseline_db).exists():
        return {"status": "no_baseline", "mismatches": []}

    b_conn = sqlite3.connect(baseline_db)
    b_conn.row_factory = sqlite3.Row
    a_conn = sqlite3.connect(actual_db)
    a_conn.row_factory = sqlite3.Row

    b_vars, b_mems = ReplayEngine(baseline_db)._snapshot_maps(b_conn, 999999)
    a_vars, a_mems = ReplayEngine(actual_db)._snapshot_maps(a_conn, 999999)

    faults = [
        dict(r)
        for r in a_conn.execute("SELECT seq, name, payload_json FROM events WHERE event_type = 'FAULT' ORDER BY seq ASC").fetchall()
    ]

    mismatches = []
    for vname, bv in b_vars.items():
        av = a_vars.get(vname)
        exp_val = bv["value_repr"]
        act_val = av["value_repr"] if av else "<missing>"
        if exp_val != act_val:
            mismatches.append({
                "kind": "variable",
                "target": vname,
                "expected": exp_val,
                "actual": act_val,
            })

    for rname, bm in b_mems.items():
        am = a_mems.get(rname)
        exp_hex = bytes(bm["data_blob"]).hex(" ")
        act_hex = bytes(am["data_blob"]).hex(" ") if am else "<missing>"
        if exp_hex != act_hex:
            mismatches.append({
                "kind": "memory",
                "target": rname,
                "expected": exp_hex,
                "actual": act_hex,
            })

    b_conn.close()
    a_conn.close()
    return {
        "status": "regression_detected" if mismatches or faults else "match",
        "fault_count": len(faults),
        "faults": faults,
        "mismatches": mismatches,
    }


class Handler(BaseHTTPRequestHandler):
    def _json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path == "/api/timeline":
            start = int(qs.get("start", ["1"])[0])
            end = int(qs.get("end", ["500"])[0])
            self._json(ENGINE.get_timeline(start, end))
        elif parsed.path.startswith("/api/state/"):
            try:
                seq = max(1, int(parsed.path.rsplit("/", 1)[1]))
            except ValueError:
                seq = 1
            ref = qs.get("from_seq")
            ref_seq = int(ref[0]) if ref else None
            self._json(ENGINE.get_state_at(seq, compare_from=ref_seq))
        elif parsed.path == "/api/regression":
            self._json(run_regression_check(BASELINE_DB, DB_PATH))
        elif parsed.path == "/api/health":
            self._json({"ok": True})
        else:
            self._json({"error": "Not found"}, status=404)


if __name__ == "__main__":
    if Path(BASELINE_BIN).exists():
        ingest_binary(BASELINE_BIN, BASELINE_DB, "baseline.bin session")
    if Path(BIN_PATH).exists():
        print("Ingested:", ingest_binary(BIN_PATH, DB_PATH, "trace.bin session"))
    srv = ThreadingHTTPServer(("127.0.0.1", 8080), Handler)
    print("TimeTrace API listening on http://127.0.0.1:8080")
    srv.serve_forever()
