INSERT INTO pacc.organizacion (tenant_id, nodo_id, tipo, codigo, nombre, padre_id) VALUES
    (101, 10, 'direccion', 'DIR', 'Dirección A', NULL),
    (202, 10, 'direccion', 'DIR', 'Dirección B', NULL),
    (101, 11, 'departamento', 'D1', 'Departamento A1', 10),
    (101, 12, 'departamento', 'D2', 'Departamento A2', 10),
    (202, 22, 'departamento', 'D1', 'Departamento B1', 10),
    (101, 13, 'unidad', 'U1', 'Unidad A', 11),
    (202, 23, 'unidad', 'U1', 'Unidad B', 22),
    (101, 14, 'centro_costo', 'C1', 'Centro A', 13),
    (101, 15, 'area', 'AR1', 'Área responsable A', 13);
