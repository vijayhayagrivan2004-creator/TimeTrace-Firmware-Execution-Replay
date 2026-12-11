import React, { useEffect, useState } from "react";

const API_BASE = "http://127.0.0.1:8080";

function renderHighlightedHex(hexPreview, changedIndices = []) {
  const bytes = (hexPreview || "").trim().split(/\s+/).filter(Boolean);
  const changedSet = new Set(changedIndices);
  return bytes.map((b, idx) => (
    <span
      key={idx}
      style={{
        display: "inline-block",
        padding: "1px 3px",
        marginRight: 3,
        marginBottom: 2,
        borderRadius: 3,
        background: changedSet.has(idx) ? "#fde047" : "transparent",
        fontWeight: changedSet.has(idx) ? 700 : 400,
        border: changedSet.has(idx) ? "1px solid #ca8a04" : "1px solid transparent",
      }}
    >
      {b}
    </span>
  ));
}

export default function App() {
  const [seq, setSeq] = useState(1);
  const [prevSeq, setPrevSeq] = useState(0);
  const [maxSeq, setMaxSeq] = useState(1);
  const [faultSeqs, setFaultSeqs] = useState([]);
  const [timeline, setTimeline] = useState([]);
  const [state, setState] = useState(null);
  const [regression, setRegression] = useState(null);

  useEffect(() => {
    fetch(`${API_BASE}/api/timeline?start=1&end=500`)
      .then((r) => r.json())
      .then((data) => {
        setTimeline(data.events || []);
        setMaxSeq(data.max_seq || 1);
        setFaultSeqs(data.fault_seqs || []);
      });
    fetch(`${API_BASE}/api/regression`)
      .then((r) => r.json())
      .then(setRegression)
      .catch(() => {});
  }, []);

  useEffect(() => {
    const query = prevSeq > 0 ? `?from_seq=${prevSeq}` : "";
    fetch(`${API_BASE}/api/state/${seq}${query}`)
      .then((r) => r.json())
      .then((data) => {
        setState(data);
        if (data.max_seq) setMaxSeq(data.max_seq);
      });
  }, [seq, prevSeq]);

  const stepTo = (nextSeq) => {
    const clamped = Math.max(1, Math.min(maxSeq || 1, Number(nextSeq) || 1));
    setPrevSeq(seq);
    setSeq(clamped);
  };

  const jumpToFault = () => {
    if (!faultSeqs.length) return;
    const nextFault = faultSeqs.find((f) => f > seq) ?? faultSeqs[0];
    stepTo(nextFault);
  };

  const primaryFault = faultSeqs[0] ?? null;
  const inPreFaultWindow =
    primaryFault !== null && seq >= Math.max(1, primaryFault - 8) && seq < primaryFault;

  const changedVarMap = new Map(
    (state?.changed_vars || []).map((d) => [d.var_name, d])
  );

  return (
    <div style={{ fontFamily: "system-ui, sans-serif", padding: 20, maxWidth: 1240, margin: "0 auto" }}>
      <h2>TimeTrace — Firmware Execution Replay</h2>

      <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 14, flexWrap: "wrap" }}>
        <button type="button" onClick={() => stepTo(1)}>|&lt; Start</button>
        <button type="button" onClick={() => stepTo(seq - 1)} disabled={seq <= 1}>&lt; Step Back</button>
        <button type="button" onClick={() => stepTo(seq + 1)} disabled={seq >= maxSeq}>Step Forward &gt;</button>
        <button
          type="button"
          onClick={jumpToFault}
          disabled={!faultSeqs.length}
          style={{ background: faultSeqs.length ? "#fee2e2" : undefined }}
        >
          Jump to Fault ({faultSeqs.length})
        </button>
        <input
          type="range"
          min={1}
          max={maxSeq}
          value={seq}
          onChange={(e) => stepTo(e.target.value)}
          style={{ flex: 1, minWidth: 160 }}
        />
        <span>
          Seq <strong>{seq}</strong> / {maxSeq}
        </span>
      </div>

      {state?.event && (
        <div
          style={{
            marginBottom: 12,
            padding: "8px 12px",
            background: inPreFaultWindow ? "#fff7ed" : "#f1f5f9",
            border: inPreFaultWindow ? "1px solid #fb923c" : "1px solid transparent",
            borderRadius: 6,
            fontSize: 13,
          }}
        >
          Active Event: <strong>#{state.event.seq}</strong> [{state.event.event_type}]{" "}
          <strong>{state.event.name}</strong> ({state.event.cycles} cyc)
          {prevSeq > 0 && ` • Diff vs Seq #${prevSeq}`}
          {inPreFaultWindow && (
            <span style={{ marginLeft: 10, color: "#c2410c", fontWeight: 600 }}>
              [Pre-Fault Context Window before #{primaryFault}]
            </span>
          )}
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "1.2fr 1fr", gap: 16 }}>
        <div>
          <h3>Event &amp; Interrupt Timeline</h3>
          <div style={{ maxHeight: 360, overflowY: "auto", border: "1px solid #ddd", borderRadius: 6 }}>
            {timeline.map((ev) => {
              const active = ev.seq === seq;
              const isFault = ev.event_type === "FAULT";
              const isIrq = ev.event_type.startsWith("IRQ_");
              return (
                <div
                  key={ev.seq}
                  onClick={() => stepTo(ev.seq)}
                  style={{
                    padding: "6px 10px",
                    cursor: "pointer",
                    background: active ? "#e0f2fe" : isFault ? "#fecaca" : isIrq ? "#fef9c3" : "transparent",
                    borderBottom: "1px solid #f0f0f0",
                    fontSize: 13,
                  }}
                >
                  <strong>#{ev.seq}</strong> [{ev.event_type}] {ev.name}{" "}
                  <span style={{ color: "#666" }}>({ev.cycles} cyc)</span>
                </div>
              );
            })}
          </div>

          <h3 style={{ marginTop: 18 }}>Regression Replay (Baseline vs Current)</h3>
          <div style={{ border: "1px solid #ddd", borderRadius: 6, padding: 10, fontSize: 12, background: "#fafafa" }}>
            <div>
              Status: <strong>{regression?.status || "loading"}</strong> | Faults: <strong>{regression?.fault_count ?? 0}</strong> | Mismatches: <strong>{regression?.mismatches?.length ?? 0}</strong>
            </div>
            {(regression?.mismatches || []).map((m, idx) => (
              <div key={idx} style={{ marginTop: 6, padding: 6, background: "#fff", borderLeft: "3px solid #dc2626" }}>
                <div><strong>{m.kind}</strong>: <code>{m.target}</code></div>
                <div>Expected: <code>{m.expected}</code></div>
                <div>Actual: <code>{m.actual}</code></div>
              </div>
            ))}
          </div>
        </div>

        <div>
          <h3>Variable States at Seq #{seq}</h3>
          {(state?.variables || []).length === 0 ? (
            <div style={{ fontSize: 13, color: "#64748b", marginBottom: 12 }}>
              No variable writes recorded at or before Seq #{seq}. Click <strong>Step Forward &gt;</strong> to advance.
            </div>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead>
                <tr>
                  <th align="left">Variable</th>
                  <th align="left">Value</th>
                  <th align="left">Diff</th>
                </tr>
              </thead>
              <tbody>
                {(state?.variables || []).map((v) => {
                  const d = changedVarMap.get(v.var_name);
                  return (
                    <tr
                      key={v.var_name}
                      style={{
                        borderBottom: "1px solid #eee",
                        background: d ? "#ecfdf5" : "transparent",
                      }}
                    >
                      <td><code>{v.var_name}</code></td>
                      <td><strong>{v.value_repr}</strong></td>
                      <td style={{ color: d ? "#047857" : "#94a3b8" }}>
                        {d ? `${d.from ?? "—"} → ${d.to}` : `@#${v.seq}`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}

          <h3 style={{ marginTop: 18 }}>Memory Snapshots</h3>
          {(state?.memory_snapshots || []).length === 0 ? (
            <div style={{ fontSize: 13, color: "#64748b" }}>
              No memory snapshot recorded at or before Seq #{seq}.
            </div>
          ) : (
            (state?.memory_snapshots || []).map((m) => (
              <div key={m.region_name} style={{ marginBottom: 10, fontSize: 12 }}>
                <div style={{ marginBottom: 4 }}>
                  <strong>{m.region_name}</strong> ({m.base_addr}, {m.size_bytes}B, snap #{m.snapshot_seq})
                  {(m.changed_byte_indices || []).length > 0 && (
                    <span style={{ marginLeft: 8, color: "#b45309" }}>
                      changed bytes: [{m.changed_byte_indices.join(", ")}]
                    </span>
                  )}
                </div>
                <div style={{ background: "#f8fafc", padding: 8, borderRadius: 4, fontFamily: "monospace" }}>
                  {renderHighlightedHex(m.hex_preview, m.changed_byte_indices || [])}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
