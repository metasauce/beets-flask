# Frontend

The frontend is a website that is statically generated on build with the help of [Vite](https://vitejs.dev/). You can find all realted files in the `frontend` folder.


We use the follow `Tech Stack`:

-   [React](https://react.dev/)
-   [Vite](https://vitejs.dev/)
-   [Tanstack router](https://tanstack.com/router/latest)
-   [MUI Core](https://mui.com/material-ui/all-components/)
-   [Lucide icons](https://lucide.dev/icons/)


## Package manager

We use [pnpm](https://pnpm.io/) 12.9.0, pinned via `packageManager` in `package.json`. Enable it with `corepack enable pnpm` or follow the [installation guide](https://pnpm.io/installation).

## Scripts

We expose some helper scripts in the package.json which you can run outside of the container. You can run them with `pnpm <script>`:

- `lint` / `format-check`: ESLint / Prettier checks.
- `check-types`: TypeScript type check.
- `analyze`: Analyze the bundle size.

The `dev` and `build` scripts are used by Vite and the Docker dev container.