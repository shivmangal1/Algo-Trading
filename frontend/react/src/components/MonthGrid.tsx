import { MONTH_NAMES, rupees, signedPercent, signedRupees, type RecordMonth } from "../lib/paperbot";

/** Strength step 1–5 from the size of the move (% of capital): 0–2, 2–5, 5–10, 10–15, 15+. */
export function monthStep(pct: number): number {
  const size = Math.abs(pct);
  return size < 2 ? 1 : size < 5 ? 2 : size < 10 ? 3 : size < 15 ? 4 : 5;
}

/**
 * Return on capital for every month, one row per year. Diverging colour: blue for a gain,
 * orange for a loss, deeper for a bigger move; every cell also prints its signed value.
 */
export function MonthGrid({ months, capital }: { months: RecordMonth[]; capital: number }) {
  const byYear = new Map<string, Map<number, RecordMonth>>();
  for (const month of months) {
    const [year, index] = month.month.split("-");
    if (!byYear.has(year)) byYear.set(year, new Map());
    byYear.get(year)!.set(Number(index) - 1, month);
  }
  const years = [...byYear.keys()].sort();
  const anyPaper = months.some(month => month.paper);

  return (
    <div className="mg">
      <div className="mg-scroll">
        <table className="mg-table">
          <thead>
            <tr><th scope="col"><span className="sr-only">Year</span></th>{MONTH_NAMES.map(name => <th key={name} scope="col">{name}</th>)}<th scope="col" className="mg-year">Year</th></tr>
          </thead>
          <tbody>
            {years.map(year => {
              const row = byYear.get(year)!;
              const total = [...row.values()].reduce((sum, month) => sum + month.pct, 0);
              return (
                <tr key={year}>
                  <th scope="row">{year}</th>
                  {MONTH_NAMES.map((name, index) => {
                    const month = row.get(index);
                    if (!month) return <td key={name} className="mg-empty" aria-label={`${name} ${year}: no data`} />;
                    const tone = month.pnl > 0 ? "gain" : month.pnl < 0 ? "loss" : "flat";
                    const label = `${name} ${year}: ${signedPercent(month.pct)} (${signedRupees(month.pnl)} on ${rupees(capital)})${month.paper ? ", paper trading" : ", backtest"}`;
                    return (
                      <td key={name} tabIndex={0} aria-label={label}
                        className={`mg-cell ${tone} s${monthStep(month.pct)}${month.paper ? " paper" : ""}`}>
                        {signedPercent(month.pct)}
                        <span className="mg-tip" role="tooltip">
                          <strong>{name} {year}</strong>
                          <span>{signedRupees(month.pnl)}</span>
                          <small>{signedPercent(month.pct, 2)} of capital · {month.paper ? "paper trading" : "backtest"}</small>
                        </span>
                      </td>
                    );
                  })}
                  <td className={`mg-year num ${total > 0 ? "positive" : total < 0 ? "negative" : ""}`}>{signedPercent(total)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="mg-key" aria-hidden="true">
        <span><i className="mg-cell loss s4" />Loss</span>
        <span><i className="mg-cell loss s1" /></span>
        <span><i className="mg-cell gain s1" /></span>
        <span><i className="mg-cell gain s4" />Gain</span>
        <span className="mg-key-note">Deeper colour = bigger move</span>
        {anyPaper ? <span><i className="mg-cell flat paper" />Paper trading month</span> : null}
      </div>
    </div>
  );
}
