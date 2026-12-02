import React, { useEffect, Component } from "react";
import { View, Text, Pressable, StyleSheet } from "react-native";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { useFonts } from "expo-font";
import { Slot, Stack, useRouter, useSegments } from "expo-router";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { StatusBar } from "expo-status-bar";
import * as SplashScreen from "expo-splash-screen";
import * as Updates from "expo-updates";
import { QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider, useAuth } from "../src/contexts/AuthContext";
import { ThemeProvider } from "../src/contexts/ThemeContext";
import { TTSProvider } from "../src/contexts/TTSContext";
import { PlanProvider } from "../src/contexts/PlanContext";
import { LanguageProvider } from "../src/contexts/LanguageContext";
import { ErrorProvider } from "../src/contexts/ErrorContext";
import { OfflineProvider } from "../src/contexts/OfflineContext";
import { ToastProvider } from "../src/components/ui/Toast";
import { AnalysisTaskRunner } from "../src/components/analysis/AnalysisTaskRunner";
import { useNotificationNavigation } from "../src/hooks/useNotificationNavigation";
// Avant le SDK ElevenLabs : il décode le JWT LiveKit (base64url) avec atob.
// Doit rester avant l'import de VoiceProvider, qui charge le SDK.
import "../src/polyfills/atobBase64Url";
// SDK voix chargé seulement hors Expo Go (WebRTC natif absent → crash à l'import)
import { VoiceProvider } from "../src/components/voice/elevenlabs";
import { setAudioModeAsync } from "expo-audio";
import { ShareIntentProvider } from "expo-share-intent";
import { createQueryClient } from "../src/utils/queryClient";
import { darkColors } from "../src/theme/colors";
import {
  useShareIntent,
  takePendingShareUrl,
} from "../src/hooks/useShareIntent";
import { useAuthResumeHandler } from "../src/hooks/useAuthResumeHandler";
import { DismissKeyboardView } from "../src/components/ui/DismissKeyboardView";

// Prevent splash screen from auto-hiding
SplashScreen.preventAutoHideAsync().catch(() => {});

// Global error boundary — catches unhandled render errors
class ErrorBoundary extends Component<
  { children: React.ReactNode },
  { hasError: boolean; error: Error | null }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    if (__DEV__) {
      console.error("[ErrorBoundary] Unhandled render error:", error, info);
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <View style={ebStyles.container}>
          <Text style={ebStyles.title}>Une erreur est survenue</Text>
          <Text style={ebStyles.message}>{this.state.error?.message}</Text>
          <Pressable
            style={ebStyles.button}
            onPress={() => this.setState({ hasError: false, error: null })}
          >
            <Text style={ebStyles.buttonText}>Réessayer</Text>
          </Pressable>
        </View>
      );
    }
    return this.props.children;
  }
}

const ebStyles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: "#0a0a0f",
    alignItems: "center",
    justifyContent: "center",
    padding: 24,
  },
  title: { color: "#ffffff", fontSize: 18, fontWeight: "600", marginBottom: 8 },
  message: {
    color: "#9ca3af",
    fontSize: 14,
    textAlign: "center",
    marginBottom: 24,
  },
  button: {
    backgroundColor: "#6366f1",
    paddingHorizontal: 24,
    paddingVertical: 12,
    borderRadius: 10,
  },
  buttonText: { color: "#ffffff", fontSize: 14, fontWeight: "600" },
});

const queryClient = createQueryClient();

export default function RootLayout() {
  const [fontsLoaded] = useFonts({
    "DMSans-Regular": require("../src/assets/fonts/DMSans-Regular.ttf"),
    "DMSans-Medium": require("../src/assets/fonts/DMSans-Medium.ttf"),
    "DMSans-SemiBold": require("../src/assets/fonts/DMSans-SemiBold.ttf"),
    "DMSans-Bold": require("../src/assets/fonts/DMSans-Bold.ttf"),
    "JetBrainsMono-Regular": require("../src/assets/fonts/JetBrainsMono-Regular.ttf"),
    "CormorantGaramond-Bold": require("../src/assets/fonts/CormorantGaramond-Bold.ttf"),
  });

  useEffect(() => {
    if (fontsLoaded) {
      SplashScreen.hideAsync().catch(() => {});
    }
  }, [fontsLoaded]);

  // Check for OTA updates on launch
  useEffect(() => {
    if (__DEV__) return; // Skip in dev mode
    (async () => {
      try {
        const update = await Updates.checkForUpdateAsync();
        if (update.isAvailable) {
          await Updates.fetchUpdateAsync();
          await Updates.reloadAsync();
        }
      } catch (e) {
        // Silent fail — non-blocking
      }
    })();
  }, []);

  // Audio session : mix with others au boot pour ne pas couper Spotify /
  // Apple Music / Deezer. Les hooks audio (useTTS, useVoiceChat) basculent
  // ensuite vers doNotMix quand l'user lance volontairement un son DeepSight.
  useEffect(() => {
    setAudioModeAsync({
      playsInSilentMode: true,
      interruptionMode: "mixWithOthers",
    }).catch(() => {
      // Silent fail — l'audio externe survivra quand même si l'app
      // n'acquiert pas de focus de toute façon.
    });
  }, []);

  if (!fontsLoaded) {
    return null;
  }

  return (
    <ErrorBoundary>
      <ShareIntentProvider
        options={{
          debug: __DEV__,
          resetOnBackground: true,
        }}
      >
        <GestureHandlerRootView style={{ flex: 1 }}>
          <SafeAreaProvider>
            <QueryClientProvider client={queryClient}>
              <ThemeProvider>
                <LanguageProvider>
                  <ErrorProvider>
                    <AuthProvider>
                      <OfflineProvider>
                        <PlanProvider>
                          <VoiceProvider>
                            <TTSProvider>
                              <ToastProvider>
                                <RootNavigator />
                              </ToastProvider>
                            </TTSProvider>
                          </VoiceProvider>
                        </PlanProvider>
                      </OfflineProvider>
                    </AuthProvider>
                  </ErrorProvider>
                </LanguageProvider>
              </ThemeProvider>
            </QueryClientProvider>
          </SafeAreaProvider>
        </GestureHandlerRootView>
      </ShareIntentProvider>
    </ErrorBoundary>
  );
}

function RootNavigator() {
  const { isAuthenticated, isLoading, forceLogout } = useAuth();
  const segments = useSegments();
  const router = useRouter();

  // Handle incoming shared URLs from TikTok, YouTube, etc.
  useShareIntent();

  // Wave 1 Mobile V2 Step 1 — sur AppState resume (background|inactive → active),
  // ping /api/auth/me pour valider la session JWT. Si 401, forceLogout() clear
  // les tokens et RootNavigator redirige automatiquement vers /(auth).
  useAuthResumeHandler({ isAuthenticated, forceLogout });

  // Toucher la notification « Analyse terminée » ouvre l'analyse.
  useNotificationNavigation(isAuthenticated && !isLoading);

  useEffect(() => {
    if (isLoading) return;

    const inAuthGroup = segments[0] === "(auth)";

    if (!isAuthenticated && !inAuthGroup) {
      router.replace("/(auth)");
    } else if (isAuthenticated && inAuthGroup) {
      // Resume a pending shared URL captured before login, if any.
      (async () => {
        try {
          // Shared video kept while signing in (dropped after 30 min).
          const pending = await takePendingShareUrl();
          if (pending) {
            router.replace({
              pathname: "/share-target",
              params: { url: pending },
            } as never);
            return;
          }
        } catch {
          // Fall through to default redirect.
        }
        router.replace("/(tabs)");
      })();
    }
  }, [isAuthenticated, isLoading, segments]);

  return (
    <View style={rootStyles.root}>
      <StatusBar style="light" backgroundColor={darkColors.bgPrimary} />
      {/* Suit les analyses lancées, où que soit l'utilisateur. Toujours monté :
          il ne sonde que connecté, et vide la liste à la déconnexion. */}
      <AnalysisTaskRunner />
      {/*
        DismissKeyboardView wraps the navigator so any tap that reaches the
        background (i.e. not absorbed by an interactive child) dismisses the
        keyboard. It only takes touches while the keyboard is open: on iOS a
        ScrollView does not scroll while one of its ancestors is the JS
        responder. ScrollView/FlatList children should set
        `keyboardShouldPersistTaps="handled"` to keep their inner buttons
        tappable while the keyboard is open.
      */}
      <DismissKeyboardView>
        <Stack
          screenOptions={{
            headerShown: false,
            contentStyle: { backgroundColor: "transparent" },
            animation: "fade",
          }}
        >
          <Stack.Screen name="(auth)" />
          <Stack.Screen name="(tabs)" />
          <Stack.Screen name="splash" />
          <Stack.Screen
            name="share-target"
            options={{ presentation: "modal", animation: "slide_from_bottom" }}
          />
          <Stack.Screen
            name="conversation"
            options={{
              presentation: "fullScreenModal",
              animation: "slide_from_bottom",
            }}
          />
        </Stack>
      </DismissKeyboardView>
    </View>
  );
}

const rootStyles = StyleSheet.create({
  root: { flex: 1, backgroundColor: darkColors.bgPrimary },
});
