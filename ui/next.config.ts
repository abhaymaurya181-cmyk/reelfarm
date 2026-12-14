import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone", // small runtime image: server.js + only the files it needs
  poweredByHeader: false,
};

export default config;
