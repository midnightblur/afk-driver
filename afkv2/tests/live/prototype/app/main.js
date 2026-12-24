import home from "./screens/home.js";
import loan from "./screens/loan.js";
import loans from "./screens/loans.js";
import members from "./screens/members.js";
import reminders from "./screens/reminders.js";
import tools from "./screens/tools.js";

const SCREENS = { home, loans, loan, reminders, tools, members };
const MENU = { home: "Home", loans: "Loans", reminders: "Reminders", tools: "Tools", members: "Members" };

function show() {
  const [name, query] = (location.hash.slice(2) || "home").split("?");
  document.querySelector("nav").innerHTML = Object.entries(MENU).map(([key, words]) => `<a class="${key === name ? "here" : ""}" href="#/${key}">${words}</a>`).join("");
  document.querySelector("main").innerHTML = (SCREENS[name] ?? home)(new URLSearchParams(query));
  document.querySelectorAll("[data-go]").forEach(row => row.onclick = () => { location.hash = row.dataset.go; });
}

addEventListener("hashchange", show);
show();
