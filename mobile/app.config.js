/**
 * Configuration Expo dynamique : complète app.json (qui reste la source).
 *
 * Android — notifications push : Expo passe par Firebase Cloud Messaging, qui
 * exige le fichier google-services.json du projet Firebase. Il n'est jamais
 * committé (dépôt public) :
 *   - EAS Build : variable d'environnement EAS de type fichier
 *     GOOGLE_SERVICES_JSON (eas env:create --type file …) ;
 *   - en local : ./google-services.json s'il existe (ignoré par git).
 * Sans ce fichier, l'app se construit quand même : seules les notifications
 * push Android sont absentes (getPushToken renvoie null).
 */

const fs = require("fs");
const path = require("path");

function resolveGoogleServicesFile() {
  if (process.env.GOOGLE_SERVICES_JSON) return process.env.GOOGLE_SERVICES_JSON;
  const localFile = path.join(__dirname, "google-services.json");
  return fs.existsSync(localFile) ? "./google-services.json" : undefined;
}

module.exports = ({ config }) => {
  const googleServicesFile = resolveGoogleServicesFile();
  return {
    ...config,
    android: {
      ...config.android,
      ...(googleServicesFile ? { googleServicesFile } : {}),
    },
  };
};
