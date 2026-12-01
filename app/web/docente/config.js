// Configuración de la página del docente. La completa quien despliega.
//   API_URL    : URL base de la API HTTP sin "/" final (Output ApiUrl del stack),
//                p. ej. "https://abc123.execute-api.us-east-1.amazonaws.com"
//   API_SECRET : secreto compartido que protege POST /sesiones (parámetro
//                SecretoDocente del stack). Déjalo vacío si el endpoint se
//                desplegó sin secreto. OJO: queda visible en el navegador;
//                sirve para frenar abuso anónimo, no es autenticación fuerte.
window.APP_CONFIG = { API_URL: "", API_SECRET: "" };
