import { members } from "../data.js";

export default () => `<h1>Members</h1><table><thead><tr><th>Name</th><th>Phone</th><th>Member since</th></tr></thead><tbody>
${members.map(member => `<tr><td>${member.name}</td><td>${member.phone}</td><td>${member.since}</td></tr>`).join("")}</tbody></table>`;
