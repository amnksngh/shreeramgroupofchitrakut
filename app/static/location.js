'use strict';
/** Ask only in response to the user's Current location button click. */
function getListingLocation(geolocation = navigator.geolocation, secure = window.isSecureContext) {
  if (!secure) return Promise.reject(new Error('Current location needs HTTPS. Enter coordinates from your maps app instead.'));
  if (!geolocation) return Promise.reject(new Error('Location is unavailable in this browser. Enter both coordinates manually.'));
  return new Promise((resolve, reject) => {
    geolocation.getCurrentPosition(position => {
      const {latitude, longitude, accuracy} = position.coords;
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
        reject(new Error('The device returned invalid coordinates. Enter both coordinates manually.'));
        return;
      }
      resolve({latitude, longitude, accuracy});
    }, error => {
      const messages = {
        1: 'Location permission was denied. Allow location in your browser settings or enter both coordinates manually.',
        2: 'Your location could not be determined. Try again outdoors or enter coordinates from your maps app.',
        3: 'Finding your location timed out. Try again or enter both coordinates manually.'
      };
      reject(new Error(messages[error.code] || 'Could not find your location. Enter both coordinates manually.'));
    }, {enableHighAccuracy:true, timeout:12000, maximumAge:0});
  });
}
