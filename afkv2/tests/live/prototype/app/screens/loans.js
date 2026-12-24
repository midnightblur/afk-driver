import { loans } from "../data.js";
import { isLate, label } from "../loan_state.js";

export default () => `<h1>Loans</h1>
<div class="bar"><label>State<select><option>All</option><option>Out</option><option>Late</option><option>Returned</option></select></label>
<label>Member<input></label><label>Due before<input type="date"></label><button>Clear filters</button><button>Print list</button><button class="main">New loan</button></div>
<table><thead><tr><th>Loan</th><th>Tool</th><th>Member</th><th>Taken on</th><th>Due back</th><th>Shelf</th><th>Deposit</th><th>State</th></tr></thead><tbody>
${loans.map(loan => `<tr data-go="#/loan?id=${loan.id}"><td><a href="#/loan?id=${loan.id}">${loan.id}</a></td><td>${loan.tool}</td><td>${loan.member}</td><td>${loan.taken}</td><td>${loan.due}</td><td>${loan.shelf}</td><td>${loan.deposit}</td>
<td><span class="chip ${isLate(loan) ? "late" : ""}">${label(loan)}</span></td></tr>`).join("")}
</tbody></table><div class="foot"><span>Rows per page: 25</span><span>1-4 of 4</span></div>`;
