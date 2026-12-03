/**
 * POLITIQUE DE CONFIDENTIALITE — Deep Sight (/legal/privacy, et /privacy)
 * Le texte vient de components/legal/PrivacyPolicyContent.tsx, partagé avec
 * l'onglet « Confidentialité » de /legal. L'app mobile et la fiche App Store
 * pointent ici.
 */

import React from "react";
import { Link } from "react-router-dom";
import { Shield, ArrowLeft } from "lucide-react";
import DoodleBackground from "../components/DoodleBackground";
import PrivacyPolicyContent, {
  PRIVACY_POLICY_LAST_UPDATE,
} from "../components/legal/PrivacyPolicyContent";

const PrivacyPolicy: React.FC = () => {
  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900 relative">
      <DoodleBackground variant="academic" />

      {/* Header */}
      <header className="border-b border-white/10 bg-slate-900/50 backdrop-blur-sm sticky top-0 z-50">
        <div className="max-w-4xl mx-auto px-4 py-4">
          <div className="flex items-center justify-between">
            <Link
              to="/"
              className="flex items-center gap-3 hover:opacity-80 transition-opacity"
            >
              <div className="w-10 h-10 rounded-xl overflow-hidden">
                <img
                  src="/deepsight-logo-cosmic.png"
                  alt="Deep Sight"
                  className="w-full h-full object-contain"
                />
              </div>
              <span className="text-xl font-bold text-white">Deep Sight</span>
            </Link>
            <Link
              to="/dashboard"
              className="px-4 py-2 bg-blue-500 hover:bg-blue-600 text-white font-medium rounded-lg transition-colors flex items-center gap-2"
            >
              <ArrowLeft className="w-4 h-4" />
              Retour
            </Link>
          </div>
        </div>
      </header>

      {/* Content */}
      <main className="max-w-4xl mx-auto px-4 py-12 relative z-10">
        <div className="text-center mb-12">
          <div className="inline-flex items-center gap-3 px-5 py-2.5 bg-blue-500/10 border border-blue-500/20 rounded-full mb-6">
            <Shield className="w-5 h-5 text-blue-400" />
            <span className="text-blue-300 font-medium">RGPD</span>
          </div>
          <h1 className="text-3xl sm:text-4xl font-bold text-white mb-3">
            Politique de confidentialité
          </h1>
          <p className="text-slate-400">
            Dernière mise à jour : {PRIVACY_POLICY_LAST_UPDATE}
          </p>
        </div>

        <PrivacyPolicyContent />

        {/* Footer links */}
        <div className="mt-8 flex flex-wrap gap-4 justify-center text-sm text-slate-400">
          <Link to="/legal" className="hover:text-white transition-colors">
            Mentions légales
          </Link>
          <span className="text-slate-600">|</span>
          <Link to="/legal/cgu" className="hover:text-white transition-colors">
            CGU
          </Link>
          <span className="text-slate-600">|</span>
          <Link to="/legal/cgv" className="hover:text-white transition-colors">
            CGV
          </Link>
          <span className="text-slate-600">|</span>
          <Link
            to="/legal/sub-processors"
            className="hover:text-white transition-colors"
          >
            Sous-traitants
          </Link>
          <span className="text-slate-600">|</span>
          <Link to="/contact" className="hover:text-white transition-colors">
            Contact
          </Link>
        </div>
      </main>
    </div>
  );
};

export default PrivacyPolicy;
