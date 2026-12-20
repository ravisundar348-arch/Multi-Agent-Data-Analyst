import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowUp,
  ArrowUpRight,
  ChartNoAxesCombined,
  MessagesSquare,
  ShieldCheck,
  Database,
  LogOut,
  Sun,
  Moon,
  Layers,
  Plus,
  Download,
  ThumbsUp,
  ThumbsDown,
  Activity,
} from "lucide-react";

const formatNumber = (x) =>
  x == null
    ? "—"
    : x.toLocaleString("en-US", {
        maximumFractionDigits: 2,
      });

let token = sessionStorage.getItem("token") || "";

async function request(path, body, method, download) {
  const response = await fetch("/api/" + path, {
    method: method || (body ? "POST" : "GET"),
    headers: {
      Authorization: token,
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    if (response.status === 401 && token) {
      sessionStorage.clear();
      location.reload();
    }
    const error = await response.json().catch(() => ({}));
    throw Error(
      typeof error.detail === "string"
        ? error.detail
        : "Request failed. Check your inputs or restart Lume.",
    );
  }
  if (download) {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download = "Lume-report." + download;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    return;
  }
  return response.json();
}

function Logo() {
  return (
    <div className="logo">
      <span>
        <Layers />
      </span>
      Lume
    </div>
  );
}

function Login({ start }) {
  const [newUser, setNewUser] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await request(
        "account/" + (newUser ? "register" : "login"),
        Object.fromEntries(new FormData(e.target)),
      );
      token = res.token;
      sessionStorage.setItem("token", token);
      start(true);
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <section>
        <Logo />
        <h1>
          Commerce insights,
          <br />
          down to the <em>order.</em>
        </h1>
        <p>
          Explore sales, delivery and customer trends. Trace every answer back
          to the query.
        </p>
        <div className="art">
          {[22, 29, 27, 38, 33, 43, 51, 43, 56, 71, 66, 84, 77, 97].map(
            (h, index) => (
              <span
                key={index}
                style={{
                  height: h + "%",
                }}
              />
            ),
          )}
        </div>
      </section>
      <form onSubmit={submit}>
        <h2>{newUser ? "Create a local account" : "Welcome back"}</h2>
        <p>
          Saved on this computer. All accounts use the same commerce dataset.
        </p>
        <label>
          Username
          <input
            name="username"
            required
            pattern="[a-zA-Z0-9_.-]{3,32}"
            placeholder="3–32 letters, digits, dots, - or _"
          />
        </label>
        <label>
          Password
          <input
            name="password"
            required
            minLength="10"
            maxLength="128"
            type="password"
            placeholder="At least 10 characters"
          />
        </label>
        <div role="alert">{message}</div>
        <button disabled={busy} className="primary">
          {newUser ? "Create account" : "Sign in"} <ArrowUpRight />
        </button>
        <button
          type="button"
          onClick={() => {
            setNewUser(!newUser);
            setMessage("");
          }}
        >
          {newUser
            ? "Already registered? Sign in"
            : "First visit? Create account"}
        </button>
      </form>
    </main>
  );
}

function Trend({ rows }) {
  const [activeIndex, setActiveIndex] = useState(null);
  if (!rows.length) return <p>No delivered sales available.</p>;
  const peak = Math.max(1, ...rows.map((x) => x[1])),
    selected =
      rows[activeIndex] || rows.reduce((a, b) => (a[1] >= b[1] ? a : b));
  return (
    <article>
      <div className="between">
        <h3>Monthly product revenue</h3>
        <small>
          {activeIndex === null ? "Peak · " : ""}
          {selected[0]} · BRL {formatNumber(selected[1])}
        </small>
      </div>
      <div className="bars">
        {rows.map(([month, value], index) => (
          <button
            key={month}
            aria-label={month + " BRL " + value}
            onFocus={() => setActiveIndex(index)}
            onMouseEnter={() => setActiveIndex(index)}
            onMouseLeave={() => setActiveIndex(null)}
            onClick={() => setActiveIndex(index)}
          >
            <span
              className={month === selected[0] ? "active" : ""}
              style={{
                height: Math.max(1, (100 * value) / peak) + "%",
              }}
            />
          </button>
        ))}
      </div>
      <div className="between">
        <small>{rows[0][0]}</small>
        <small>Months with delivered sales</small>
        <small>{rows.at(-1)[0]}</small>
      </div>
    </article>
  );
}

function Changes({ result }) {
  const facts = Object.fromEntries(result.facts.map((fact) => [fact.id, fact]));
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Group</th>
            {result.labels.map((l) => (
              <th key={l}>{l}</th>
            ))}
            <th>Change</th>
            <th>Relative</th>
          </tr>
        </thead>
        <tbody>
          {result.changes.map((change) => (
            <tr key={change.group}>
              <td>{change.group.replaceAll("_", " ")}</td>
              {[change.before, change.after].map((id) => (
                <td key={id}>
                  {formatNumber(facts[id].value)} {facts[id].unit}
                </td>
              ))}
              <td>
                {change.delta > 0 ? "+" : ""}
                {formatNumber(change.delta)} {change.unit}
              </td>
              <td>
                {change.percent == null
                  ? "—"
                  : formatNumber(change.percent) + "%"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FactBars({ rows, max }) {
  return (
    <div className="scroll">
      {rows.map((fact) => (
        <div className="bar" key={fact.id}>
          <span>{fact.label.replaceAll("_", " ")}</span>
          <i>
            <b
              style={{
                width: (100 * fact.value) / max + "%",
              }}
            />
          </i>
          <strong>
            {formatNumber(fact.value)} {fact.unit}
          </strong>
        </div>
      ))}
    </div>
  );
}

function EvidenceTable({ rows }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Fact</th>
            <th>Group</th>
            <th>Value</th>
            <th>Observations</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((fact) => (
            <tr key={fact.id}>
              <td>{fact.id}</td>
              <td>{fact.label}</td>
              <td>
                {formatNumber(fact.value)} {fact.unit}
              </td>
              <td>{formatNumber(fact.observations)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function QueryDetails({ result }) {
  return (
    <>
      <pre>{result.sql}</pre>
      <p>Parameters · {result.params.join(" / ")}</p>
      <small>{[...result.checks, ...result.repairs].join(" · ")}</small>
      <p>Snapshot · {result.snapshot.slice(0, 16)}</p>
    </>
  );
}

function Overview({ info }) {
  return (
    <>
      <div className="stats">
        {[
          ["Orders", formatNumber(info.counts.orders)],
          ["Customers", formatNumber(info.people)],
          ["Delivered", formatNumber(info.delivered)],
          [
            "Product revenue",
            "R$ " +
              formatNumber(
                info.monthly.reduce((total, [, revenue]) => total + revenue, 0),
              ),
          ],
        ].map(([k, value]) => (
          <article key={k}>
            <small>{k}</small>
            <h2>{value}</h2>
          </article>
        ))}
      </div>
      <Trend rows={info.monthly} />
      <p>
        Revenue includes delivered product prices and excludes freight. Boundary
        months may have partial coverage.
      </p>
    </>
  );
}

function QuestionForm({ question, onChange, ask, busy }) {
  return (
    <>
      <form
        className="ask"
        onSubmit={(event) => {
          event.preventDefault();
          ask(question);
        }}
      >
        <input
          maxLength="240"
          value={question}
          onChange={(event) => onChange(event.target.value)}
          placeholder="Ask a question about your data"
          aria-label="Question"
        />
        <button className="primary" aria-label="Ask" disabled={busy}>
          <ArrowUp />
        </button>
      </form>
      <div className="tools">
        {[
          "Top 5 categories by revenue",
          "Delivery rate by state",
          "Average item price last year",
          "Orders by status",
          "Compare revenue by state in 2017 vs 2018",
          "Delivery rate in SP vs RJ",
        ].map((x) => (
          <button disabled={busy} key={x} onClick={() => ask(x)}>
            {x}
          </button>
        ))}
      </div>
    </>
  );
}

function Evaluation({ real, digest }) {
  return (
    <article>
      <h2>
        {real.passed} / {real.cases.length} regression checks
      </h2>
      <p>{real.scope}</p>
      {digest !== real.snapshot && (
        <p role="alert">Recorded on another snapshot</p>
      )}
      <p>
        Recorded median {real.median_ms} ms · 95th percentile{" "}
        {Math.round(real.p95_ms)} ms
      </p>
      {real.cases.map((x) => (
        <div className="between check" key={x.question}>
          <span>{x.question}</span>
          <small>
            {x.passed ? "Pass" : "Fail"} · {x.ms} ms
          </small>
        </div>
      ))}
    </article>
  );
}

function Result({ result, notify }) {
  const [view, setView] = useState("Chart");
  const [voted, setVoted] = useState(false);
  const rows = result.facts || [],
    max = Math.max(1, ...rows.map((x) => x.value));
  return (
    <article>
      <small className={result.status.startsWith("VERIFIED") ? "good" : "warn"}>
        <ShieldCheck />
        {result.status.replaceAll("_", " ")}
      </small>
      <h3>{result.answer}</h3>
      {result.plan && (
        <>
          <small>
            {result.cached ? "Session cache" : result.provider} · Tier{" "}
            {result.tier} · {result.ms} ms
          </small>
          <div className="tabs">
            {["Chart", "Evidence", "SQL & checks"].map((x) => (
              <button
                key={x}
                className={view === x ? "selected" : ""}
                onClick={() => setView(x)}
              >
                {x}
              </button>
            ))}
          </div>
          {result.changes && view === "Chart" && <Changes result={result} />}
          {view === "Chart" ? (
            <FactBars rows={rows} max={max} />
          ) : view === "Evidence" ? (
            <EvidenceTable rows={rows} />
          ) : (
            <QueryDetails result={result} />
          )}
          {result.notes.map((n) => (
            <p key={n}>{n}</p>
          ))}
          {rows.length > 0 && (
            <div className="tools">
              {["pdf", "csv", "md"].map((k) => (
                <button
                  key={k}
                  onClick={() =>
                    request(
                      k === "md"
                        ? "report/" + result.id
                        : "export/" + result.id + "/" + k,
                      null,
                      "GET",
                      k,
                    ).catch((error) => notify(error.message))
                  }
                >
                  <Download />
                  {k.toUpperCase()}
                </button>
              ))}
              {voted ? (
                <small>Feedback saved</small>
              ) : (
                ["helpful", "incorrect"].map((rating, index) => (
                  <button
                    key={rating}
                    aria-label={rating}
                    onClick={() =>
                      request("feedback", {
                        id: result.id,
                        rating,
                      })
                        .then(() => setVoted(true))
                        .catch((error) => notify(error.message))
                    }
                  >
                    {index ? <ThumbsDown /> : <ThumbsUp />}
                  </button>
                ))
              )}
            </div>
          )}
        </>
      )}
    </article>
  );
}

function Workspace({ logout, dark, toggle }) {
  const [info, setInfo] = useState(null);
  const [page, setPage] = useState("Overview");
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState([]);
  const [busy, setBusy] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [tests, setTests] = useState(null);
  useEffect(() => {
    request("schema")
      .then(setInfo)
      .catch((error) => setErrorMessage(error.message));
  }, []);
  useEffect(() => {
    if (page === "Evaluation")
      request("evaluation")
        .then(setTests)
        .catch((error) => setErrorMessage(error.message));
  }, [page]);
  async function ask(text) {
    if (!text.trim() || busy) return;
    setPage("Analyst");
    setBusy(true);
    setErrorMessage("");
    setQuestion("");
    try {
      const result = await request("chat", {
        question: text,
      });
      setHistory((old) => [[text, result], ...old].slice(0, 30));
    } catch (e) {
      setErrorMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (!info)
    return (
      <article>
        {errorMessage || "Opening dataset…"}
        {errorMessage && <button onClick={logout}>Sign out</button>}
      </article>
    );
  const [digest, source, first, last] = info.snapshot,
    real = tests?.real;
  return (
    <div className="layout">
      <aside>
        <Logo />
        <nav>
          {[
            ["Overview", ChartNoAxesCombined],
            ["Analyst", MessagesSquare],
            ["Metrics", Database],
            ["Evaluation", Activity],
          ].map(([name, Icon]) => (
            <button
              key={name}
              className={page === name ? "on" : ""}
              onClick={() => setPage(name)}
            >
              <Icon />
              {name}
            </button>
          ))}
        </nav>
        <div className="bottom">
          <small>{info.cloud ? "OpenRouter configured" : "Local rules"}</small>
          <button onClick={toggle}>
            {dark ? <Sun /> : <Moon />}
            {dark ? "Light" : "Dark"} mode
          </button>
          <button onClick={logout}>
            <LogOut />
            Sign out
          </button>
        </div>
      </aside>
      <main>
        <div className="between">
          <small>
            <Database />
            {source} · {first} – {last}
          </small>
          <small>{info.user}</small>
        </div>
        <h1>
          {page === "Overview"
            ? "Commerce overview"
            : page === "Analyst"
              ? "Ask your data"
              : page}
        </h1>
        {errorMessage && <p role="alert">{errorMessage}</p>}
        {page === "Overview" && <Overview info={info} />}
        {["Overview", "Analyst"].includes(page) && (
          <QuestionForm
            question={question}
            onChange={setQuestion}
            ask={ask}
            busy={busy}
          />
        )}
        {page === "Analyst" && (
          <>
            {history.length > 0 && (
              <button
                disabled={busy}
                onClick={() =>
                  request("reset", {})
                    .then(() => setHistory([]))
                    .catch((error) => setErrorMessage(error.message))
                }
              >
                <Plus />
                New conversation
              </button>
            )}
            {busy && (
              <p role="status">
                Checking your question, running SQL and reconciling the results…
              </p>
            )}
            {history.map(([question, result]) => (
              <section key={result.id}>
                <h3 className="question">{question}</h3>
                <Result result={result} notify={setErrorMessage} />
              </section>
            ))}
          </>
        )}
        {page === "Metrics" && (
          <>
            <p>
              Filter with a state code such as SP, a year, last month, last
              quarter or last year. Relative periods use {last} as the reference
              date.
            </p>
            {Object.entries(info.metrics).map(([k, value]) => (
              <article key={k}>
                <h3>
                  {{
                    itemprice: "Average item price",
                    cancelrate: "Cancellation rate",
                    deliveryrate: "Delivery rate",
                    delivered: "Delivered orders",
                  }[k] || k}
                </h3>
                <p>{value}</p>
              </article>
            ))}
          </>
        )}
        {page === "Evaluation" && real && (
          <Evaluation real={real} digest={digest} />
        )}
      </main>
    </div>
  );
}

function App() {
  const [signedIn, setSignedIn] = useState(!!token);
  const [dark, setDark] = useState(localStorage.theme === "dark");
  useEffect(() => {
    document.body.className = dark ? "dark" : "";
    localStorage.theme = dark ? "dark" : "light";
  }, [dark]);
  async function logout() {
    try {
      await request("session", null, "DELETE");
    } finally {
      token = "";
      sessionStorage.removeItem("token");
      setSignedIn(false);
    }
  }
  return signedIn ? (
    <Workspace logout={logout} dark={dark} toggle={() => setDark(!dark)} />
  ) : (
    <Login start={setSignedIn} />
  );
}

createRoot(document.getElementById("root")).render(<App />);
