import { registerRootComponent } from 'expo';
import React from 'react';
import { GymMate } from '../shared/GymMate';

function App() {
  return <GymMate variant="trainer" apiUrl={process.env.EXPO_PUBLIC_API_URL} />;
}

registerRootComponent(App);
