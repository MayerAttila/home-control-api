// The React Email preview CLI calls listen(port, callback) without a host.
// Restrict only that HTTP listener in the local preview process.
const { Server } = require("node:http");
const listen = Server.prototype.listen;
Server.prototype.listen = function (...args) {
  if (args[0] === 3030 && typeof args[1] === "function") {
    args.splice(1, 0, "127.0.0.1");
  }
  return listen.apply(this, args);
};
