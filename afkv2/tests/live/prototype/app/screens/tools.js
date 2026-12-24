import { tools } from "../data.js";

export default () => `<h1>Tools</h1><div class="bar"><label>Name<input></label><button class="main">Add tool</button></div>
<table><thead><tr><th>Name</th><th>Shelf</th><th>Bought in</th></tr></thead><tbody>${tools.map(tool => `<tr><td>${tool.name}</td><td>${tool.shelf}</td><td>${tool.bought}</td></tr>`).join("")}</tbody></table>`;
