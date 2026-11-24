const { spawn } = require("child_process");
const path = require("path");
const electronPath = require("electron");

const env = { ...process.env };
delete env.ELECTRON_RUN_AS_NODE;

const child = spawn(electronPath, [__dirname, ...process.argv.slice(2)], {
  cwd: __dirname,
  env,
  stdio: "inherit",
});
child.on("exit", (code) => process.exit(code ?? 0));
