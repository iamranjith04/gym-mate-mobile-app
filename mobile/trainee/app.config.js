const app = require('./app.json').expo;

module.exports = () => ({
  ...app,
  plugins: [
    ['expo-location', {
      locationWhenInUsePermission: 'Allow Gym Mate to use location to find nearby gyms and jobs.',
    }],
    ...(process.env.GOOGLE_MAPS_API_KEY
      ? [['react-native-maps', { androidGoogleMapsApiKey: process.env.GOOGLE_MAPS_API_KEY }]]
      : []),
  ],
  ios: {
    ...app.ios,
    infoPlist: {
      ...(app.ios?.infoPlist || {}),
      NSLocationWhenInUseUsageDescription: 'Gym Mate uses your location to find nearby gyms and jobs.',
    },
  },
});
