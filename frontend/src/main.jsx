import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import '@fontsource/silkscreen/latin-400.css';
import '@fontsource/silkscreen/latin-700.css';
import '@fontsource-variable/pixelify-sans/wght.css';
import '@fontsource-variable/jetbrains-mono/wght.css';
import './theme.css';
import './broadsheet.css';
import './history.css';
import '@fontsource-variable/inter/wght.css';
import './polish.css';

createRoot(document.getElementById('root')).render(<App />);
