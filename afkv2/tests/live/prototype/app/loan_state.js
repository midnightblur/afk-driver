import { TODAY } from "./data.js";

/** A loan that is out counts as late from the day after its due date. */
export const isLate = loan => loan.state === "out" && loan.due < TODAY;
export const label = loan => loan.state === "back" ? "Returned" : isLate(loan) ? "Late" : "Out";
