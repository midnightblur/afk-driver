# Components

- A form field is a component of `fields.js`: `textField` for 1 line of text, `multiPick` for a field that takes several values. A screen draws no `input` and no `select` of its own.
- A field that the user must fill gets `required: true`. Its label then shows a star, and the error shows when the user leaves the field empty. Call `check()` before a save.
- `ask` of `dom.js` asks a yes or no question. Do not use `confirm`.
