-- Después de aislamiento.sql, una sola vez por base de ensayo.
INSERT INTO pacc.ejercicio (tenant_id, ejercicio_id, anio, moneda) VALUES (101, 1002, 2027, 'DOP');
INSERT INTO pacc.auxiliares_presupuestarios (tenant_id, codigo_auxiliar, nombre) VALUES
    (101, '211101', 'Auxiliar de A'), (202, '211101', 'Auxiliar de B'),
    (202, 'EXCLUSIVO-B', 'Solo para B')
ON CONFLICT (tenant_id,codigo_auxiliar) DO NOTHING;

-- El mismo código de negocio se puede repetir en otra institución o ejercicio.
DO $$
DECLARE
    t bigint; e bigint;
    partida bigint; programa bigint; subprograma bigint; actividad bigint;
    proyecto bigint; fondo bigint; fuente bigint; financiador bigint;
BEGIN
    FOR t, e IN VALUES (101,1001), (101,1002), (202,2001) LOOP
        INSERT INTO pacc.partida (tenant_id, ejercicio_id, codigo, nombre)
            VALUES (t,e,'P.01','Materiales') RETURNING partida_id INTO partida;
        INSERT INTO pacc.programa (tenant_id, ejercicio_id, codigo, nombre)
            VALUES (t,e,'01','Docencia') RETURNING programa_id INTO programa;
        INSERT INTO pacc.subprograma (tenant_id, ejercicio_id, programa_id, codigo, nombre)
            VALUES (t,e,programa,'02','Ciencias') RETURNING subprograma_id INTO subprograma;
        INSERT INTO pacc.actividad (tenant_id, ejercicio_id, subprograma_id, codigo, nombre)
            VALUES (t,e,subprograma,'03','Equipamiento') RETURNING actividad_id INTO actividad;
        INSERT INTO pacc.proyecto (tenant_id, ejercicio_id, codigo, nombre)
            VALUES (t,e,'PR-01','Laboratorio') RETURNING proyecto_id INTO proyecto;
        INSERT INTO pacc.fondo (tenant_id, ejercicio_id, codigo, nombre)
            VALUES (t,e,'F-01','Docencia') RETURNING fondo_id INTO fondo;
        INSERT INTO pacc.fuente (tenant_id, ejercicio_id, codigo, nombre)
            VALUES (t,e,'FR-01','Ingresos propios') RETURNING fuente_id INTO fuente;
        INSERT INTO pacc.financiador (tenant_id, ejercicio_id, codigo, nombre)
            VALUES (t,e,'FI-01','Universidad') RETURNING financiador_id INTO financiador;

        INSERT INTO pacc.clasificacion_presupuestaria
            (tenant_id,ejercicio_id,partida_id,codigo_auxiliar,actividad_id,
             proyecto_id,fondo_id,fuente_id,financiador_id)
        VALUES (t,e,partida,'211101',actividad,proyecto,fondo,fuente,financiador);
        INSERT INTO pacc.correspondencia_ccp
            (tenant_id,ejercicio_id,codigo_ccp,descripcion_ccp,cuenta_contable,descripcion_contable)
        VALUES (t,e,'2.1.1.1.01','Ejemplo CCP','01-01','Cuenta uno'),
               (t,e,'2.1.1.1.01','Ejemplo CCP','01-02','Cuenta dos');
    END LOOP;
END $$;
