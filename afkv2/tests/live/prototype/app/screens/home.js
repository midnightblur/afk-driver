import { TODAY, loans, tools } from "../data.js";
import { isLate } from "../loan_state.js";

const card = (words, count) => `<div class="card"><b>${count}</b>${words}</div>`;

export default () => `<h1>Today at the desk</h1>
<div class="cards">${card("Out now", loans.filter(loan => loan.state === "out").length)}${card("Due today", loans.filter(loan => loan.state === "out" && loan.due === TODAY).length)}
${card("Late", loans.filter(isLate).length)}${card("Free tools", tools.length - loans.filter(loan => loan.state === "out").length)}</div>
<h2>Latest returns</h2>
<table><thead><tr><th>Tool</th><th>Member</th><th>Returned on</th></tr></thead>
<tbody><tr><td>Belt sander</td><td>Mia Stone</td><td>2026-03-05</td></tr></tbody></table>`;
