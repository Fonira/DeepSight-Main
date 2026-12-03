import React from "react";
import { Tabs } from "expo-router";
import { CustomTabBar } from "@/components/navigation/CustomTabBar";

/**
 * Quatre onglets : Accueil · Bibliothèque · Tuteur · Profil.
 * Les autres écrans sont des routes cachées de la barre (href: null) :
 * analyse, révision d'une vidéo, abonnement (ouvert depuis Profil).
 */
export default function TabsLayout() {
  return (
    <Tabs
      tabBar={(props) => <CustomTabBar {...props} />}
      // Retour = écran précédent (sinon : toujours l'Accueil depuis une
      // route cachée comme l'analyse ou la révision).
      backBehavior="history"
      screenOptions={{
        headerShown: false,
        // Les onglets non affichés ne se redessinent plus en arrière-plan.
        freezeOnBlur: true,
      }}
    >
      <Tabs.Screen name="index" options={{ title: "Accueil" }} />
      <Tabs.Screen name="library" options={{ title: "Bibliothèque" }} />
      <Tabs.Screen name="tutor" options={{ title: "Tuteur" }} />
      <Tabs.Screen name="profile" options={{ title: "Profil" }} />
      {/* Routes cachées de la tab bar */}
      <Tabs.Screen
        name="analysis/[id]"
        options={{ href: null, title: "Analyse" }}
      />
      <Tabs.Screen
        name="revise/[id]"
        options={{ href: null, title: "Réviser" }}
      />
      <Tabs.Screen
        name="subscription"
        options={{ href: null, title: "Abonnement" }}
      />
    </Tabs>
  );
}
