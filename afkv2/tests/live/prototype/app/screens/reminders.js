import { loans } from "../data.js";
import { isLate } from "../loan_state.js";

export default () => `<h1>Reminders</h1>
<div class="bar"><label>Send by<select><option>Text message</option><option>Email</option></select></label><button class="main">Send to all</button><button>Skip this week</button></div>
<table><thead><tr><th>Member</th><th>Tool</th><th>Due back</th><th>Days late</th><th>Last reminder</th><th>Send</th></tr></thead><tbody>
${loans.filter(isLate).map(loan => `<tr><td>${loan.member}</td><td>${loan.tool}</td><td>${loan.due}</td><td>4</td><td>${loan.reminder}</td><td><input type="checkbox" checked></td></tr>`).join("")}
</tbody></table>`;
