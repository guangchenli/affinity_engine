module mac(input [3:0] A, input [2:0] B, input [5:0] C, output [7:0] R);
  assign R = A*B + C;
endmodule
