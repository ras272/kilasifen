import { AsciiField } from '@/components/ascii-field';
import { Brand } from '@/components/brand';
import { gitConfig } from '@/lib/shared';
import Link from 'next/link';

export default function HomePage() {
  return (
    <div className="landing">
      <AsciiField className="landing-field" />

      <header className="landing-bar">
        <Link className="landing-home" href="/" aria-label="KilaSifen Docs, inicio">
          <Brand />
        </Link>
        <nav className="landing-links" aria-label="Principal">
          <Link href="/docs">Documentación</Link>
          <a href={`https://github.com/${gitConfig.user}/${gitConfig.repo}`}>GitHub</a>
        </nav>
      </header>

      <main className="landing-hero">
        <h1>Una API sencilla para conectar con SIFEN.</h1>
        <div className="landing-strip">
          <p className="landing-lead">
            Vos enviás la venta; KilaSifen arma el XML, lo firma, lo transmite a SIFEN y sigue
            su estado.
          </p>
          <p className="landing-note">
            Código abierto (MIT). Lo instalás y operás en tu propia infraestructura. Está en
            alpha.
          </p>
          <Link className="landing-action" href="/docs/inicio-rapido">
            Comenzar
          </Link>
        </div>
      </main>
    </div>
  );
}
