INSERT INTO pacc.unspsc VALUES (101,'14111507','Papel'), (202,'14111507','Papel B')
ON CONFLICT (tenant_id,codigo_unspsc) DO NOTHING;
INSERT INTO pacc.auxiliares_presupuestarios VALUES (101,'211101','Útiles'), (202,'211101','Útiles B')
ON CONFLICT (tenant_id,codigo_auxiliar) DO NOTHING;
INSERT INTO pacc.unidades_medida VALUES (101,'RES','Resma'), (202,'RES','Resma B'), (202,'UND','Unidad B')
ON CONFLICT (tenant_id,codigo_unidad) DO NOTHING;
INSERT INTO pacc.insumo VALUES
(101,'INS-0001',1,'Resma de papel',NULL,'14111507','211101','RES',12.50,'ACTIVO','2027-01-01'),
(202,'INS-0001',1,'Resma de papel',NULL,'14111507','211101','RES',30.00,'ACTIVO','2027-01-01')
ON CONFLICT (tenant_id,codigo_insumo,revision) DO NOTHING;
