/** Sample data behind the first port, the production build behind the next one. */
export const port = Number(process.env.LASTFIX_UI_PORT ?? 8771);
export const samples = `http://127.0.0.1:${port}`;
export const production = `http://127.0.0.1:${port + 1}`;
