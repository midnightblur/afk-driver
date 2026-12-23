# Parcel routes

- `app/screens/` holds 1 file per screen, and `app/data.js` holds the data in memory.
- `node build.mjs` copies `app/` to `dist/`. The server serves `dist/`.
- `node --test tests/data.test.mjs` runs the tests.
