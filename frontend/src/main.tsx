import React from 'react';
import { createRoot } from 'react-dom/client';

function App() {
  return <main><h1>OpenAnalyst</h1><p>Your open, bring-your-own-key AI data analyst.</p></main>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>);
