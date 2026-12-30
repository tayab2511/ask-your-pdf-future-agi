import { defineRailway, project, service, volume } from "railway/iac";

export default defineRailway(() => {
  const data = volume("ask-your-pdf-data", { region: "us-west2", sizeMB: 500 });
  const web = service("ask-your-pdf", {
    build: { builder: "DOCKERFILE", dockerfilePath: "Dockerfile" },
    replicas: { "us-west2": 1 },
    healthcheck: "/api/health",
    healthcheckTimeout: 120,
    volumeMounts: { "/data": data },
  });
  return project("Ask Your PDF", { variables: { managed: false }, resources: [web, data] });
});
