import { loans } from "../data.js";
import { isLate, label } from "../loan_state.js";

const field = (name, value) => `<div><dt>${name}</dt><dd>${value}</dd></div>`;

export default query => {
  const loan = loans.find(one => one.id === Number(query.get("id"))) ?? loans[0];
  return `<h1>Loan ${loan.id} <span class="chip ${isLate(loan) ? "late" : ""}">${label(loan)}</span></h1>
<div class="bar"><button class="main">Take back</button><button>Extend</button><button>Report damage</button><button>Print receipt</button></div>
<h2>Loan</h2><dl>${field("Tool", loan.tool)}${field("Shelf", loan.shelf)}${field("Taken on", loan.taken)}${field("Due back", loan.due)}</dl>
<h2>Member</h2><dl>${field("Name", loan.member)}${field("Phone", "555 0101")}${field("Member since", "2022")}${field("Open loans", 1)}</dl>
<h2>Deposit</h2><dl>${field("Amount", loan.deposit)}${field("Paid by", "Card")}${field("Kept for damage", "0.00")}</dl>
<h2>History</h2><table><thead><tr><th>When</th><th>Who</th><th>What</th></tr></thead><tbody><tr><td>${loan.taken}</td><td>Dan</td><td>Handed out</td></tr></tbody></table>`;
};
