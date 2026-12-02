/**
 * Réglages d'appel vocal propres à l'appareil.
 *
 * pushToTalk : le micro reste coupé, on maintient le bouton pour parler
 * (pratique dans le bruit ou pour couper la parole à l'agent proprement).
 * Sinon : mains libres, l'agent détecte seul la fin de la phrase.
 */

import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import AsyncStorage from "@react-native-async-storage/async-storage";

interface VoiceUiState {
  pushToTalk: boolean;
  setPushToTalk: (value: boolean) => void;
}

export const useVoiceUiStore = create<VoiceUiState>()(
  persist(
    (set) => ({
      pushToTalk: false,
      setPushToTalk: (pushToTalk) => set({ pushToTalk }),
    }),
    {
      name: "deepsight-voice-ui",
      storage: createJSONStorage(() => AsyncStorage),
    },
  ),
);
