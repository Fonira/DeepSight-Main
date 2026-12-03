/**
 * DismissKeyboardView — ferme le clavier quand on touche une zone vide.
 *
 * Posé à la racine de l'app autour de la navigation : un toucher qu'aucun
 * enfant interactif (TextInput, Pressable, Button…) ne prend remonte jusqu'ici
 * et ferme le clavier.
 *
 * Il ne prend le toucher QUE quand le clavier est ouvert. Sur iOS (nouvelle
 * architecture), une ScrollView refuse de défiler dès qu'un de ses ancêtres
 * est le « répondeur » JS (RCTScrollViewComponentView,
 * _shouldDisableScrollInteraction). L'ancien Pressable racine devenait ce
 * répondeur pour tout doigt posé sur du texte simple : le texte d'une
 * analyse ne défilait plus du tout.
 */

import React from "react";
import { Keyboard, StyleSheet, View, type ViewProps } from "react-native";

/** Le toucher remonté jusqu'à la racine ne sert qu'à fermer le clavier. */
export const shouldCaptureTouchForKeyboard = (): boolean =>
  Keyboard.isVisible();

export const DismissKeyboardView: React.FC<ViewProps> = ({
  children,
  style,
  ...rest
}) => {
  return (
    <View
      style={[styles.container, style]}
      onStartShouldSetResponder={shouldCaptureTouchForKeyboard}
      onResponderRelease={() => Keyboard.dismiss()}
      {...rest}
    >
      {children}
    </View>
  );
};

const styles = StyleSheet.create({
  container: { flex: 1 },
});

export default DismissKeyboardView;
